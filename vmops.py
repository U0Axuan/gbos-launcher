"""Managed VM control and cold migration. Included in the isolated worker."""
import json
import os
from pathlib import Path
import queue
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import hashlib


def disk_op(tool, *args):
    result = subprocess.run([tool, *args], check=True, stdout=subprocess.PIPE, timeout=1800)
    return result.stdout


def check_disks(folder, tool, repair_check=False):
    base = folder / 'base.qcow2'
    user = folder / 'userdata.qcow2'
    for path in (base, user):
        if not path.exists() and path == user:
            continue
        info = json.loads(disk_op(tool, 'info', '--output=json', path))
        if info['format'] != 'qcow2' or info.get('data-file'):
            raise ValueError('仅支持标准 QCOW2 磁盘')
        backing = info.get('backing-filename')
        if backing and (path == base or (folder / backing).resolve() != base.resolve()):
            raise ValueError('发现非标准磁盘依赖，已停止，请检查原盘')
        if repair_check:
            print('只读检查', path.name)
            disk_op(tool, 'check', '-f', 'qcow2', path)


def request(proc, name, arguments=None, ident=None):
    data = (json.dumps({'execute': name, 'id': ident or name, **({'arguments':arguments} if arguments else {})})+'\n').encode()
    while data:
        n = proc.stdin.write(data)
        if not n:
            raise BrokenPipeError('QMP 管道已关闭')
        data = data[n:]
    proc.stdin.flush()


def process_sample(proc):
    """Host CPU seconds, resident bytes and cumulative IO counters for QEMU."""
    if os.name == 'nt':
        import ctypes as ct
        kernel = ct.windll.kernel32
        handle = ct.c_void_p(int(proc._handle))
        stamps = [ct.c_uint64() for _ in range(4)]
        mem = (ct.c_size_t * 12)()
        # PROCESS_MEMORY_COUNTERS starts with two DWORDs on Windows x64.
        mem[0] = 80
        io = (ct.c_uint64 * 6)()
        if not kernel.GetProcessTimes(handle, *[ct.byref(x) for x in stamps]):
            raise OSError('GetProcessTimes')
        if not kernel.K32GetProcessMemoryInfo(handle, ct.byref(mem), 80):
            raise OSError('GetProcessMemoryInfo')
        if not kernel.GetProcessIoCounters(handle, ct.byref(io)):
            raise OSError('GetProcessIoCounters')
        return ((stamps[2].value+stamps[3].value)/1e7,mem[2],io[3],io[4])
    path = Path('/proc')/str(proc.pid)
    stats = (path/'stat').read_text().rsplit(')',1)[1].split()
    counters = dict(line.split(': ') for line in (path/'io').read_text().splitlines())
    return ((int(stats[11])+int(stats[12]))/os.sysconf('SC_CLK_TCK'),
            int(stats[21])*os.sysconf('SC_PAGE_SIZE'),int(counters['rchar']),int(counters['wchar']))


class ProcessMeter:
    def __init__(self):
        self.last = None
        self.history = []
        self.samples = self.total_cpu = self.peak_cpu = self.peak_mib = 0
        self.duration = self.high_seconds = self.peak_read = self.peak_write = 0

    def sample(self,proc,now):
        try:
            cpu,rss,rd,wr = process_sample(proc)
        except (OSError,AttributeError,ValueError,KeyError,IndexError):
            return {}
        old = self.last
        self.last = (now,cpu,rd,wr)
        if not old or now <= old[0]:
            return {}
        seconds = now-old[0]
        percent = max(0,min(100,100*(cpu-old[1])/seconds/(os.cpu_count() or 1)))
        self.history = (self.history+[round(percent,1)])[-60:]
        self.samples += 1
        self.total_cpu += percent * seconds
        self.duration += seconds
        if percent >= 80:
            self.high_seconds += seconds
        read = max(0,rd-old[2])/seconds/1048576
        write = max(0,wr-old[3])/seconds/1048576
        self.peak_read = max(self.peak_read,read)
        self.peak_write = max(self.peak_write,write)
        self.peak_cpu = max(self.peak_cpu, percent)
        self.peak_mib = max(self.peak_mib, round(rss / 1048576))
        return dict(Samples=self.samples, MeanCPU=round(self.total_cpu/self.duration,1),
                    HighSeconds=int(self.high_seconds),PeakRead=round(self.peak_read,2),PeakWrite=round(self.peak_write,2),
                    PeakCPU=round(self.peak_cpu,1), PeakMiB=self.peak_mib,
                    Sampled=True,CPUPercent=round(percent,1),Resident=round(rss/1048576),
                    Reads=round(read,2),
                    Writes=round(write,2),History=self.history)


class AcceleratorError(RuntimeError):
    pass


def check_accelerator_error(data):
    text = data.decode('utf-8', errors='replace').strip()
    if text:
        print(text, flush=True)
    if any(token in text.lower() for token in (
            'whpx: no accelerator found', 'failed to initialize whpx',
            'invalid accelerator whpx', 'whpx is not supported')):
        raise AcceleratorError('WHPX 初始化失败，请检查 Windows 监控程序运行状态。')


class UnconfirmedShutdown(RuntimeError):
    pass


def panic_reason(log):
    if b'Kernel panic - not syncing' not in log:
        return ''
    if b'init[1] trap invalid opcode' in log and b'Attempted to kill init!' in log:
        if b'<c5> f8 57 c0' in log.lower():
            return 'init 执行 AVX 指令失败，客体已停止。关闭 QEMU 后请检查内核 AVX 测试结果。'
        return 'init 遇到非法指令，客体已停止。请检查串口日志及 CPU 兼容性。'
    return '客体内核异常，请检查串口日志'


class SleepImage:
    tag='gbos-sleep-v1'

    def __init__(self,user,tool,cmd,hardware):
        import re
        self.path=user.with_suffix('.sleep')
        self.display_path=user.with_suffix('.sleep-display.json')
        self.screen=hardware.get('Screen','')
        self.backend=cmd[cmd.index('-display')+1].split(',')[0] if '-display' in cmd else ''
        self.user=user
        self.tool=tool
        self.loading=self.path.exists()
        self.saving=False
        self.disabled=bool(hardware.get('Discard') or hardware.get('ExtraISO'))
        self.notice=''
        self.saved=False
        self.expected=None
        self.required=(int(hardware.get('RAM') or 4)+1)*1024**3
        # Serial output and the ephemeral ADB port change every session.
        args=[re.sub(r'hostfwd=tcp:127\.0\.0\.1:\d+-:5555','adb',x) for x in cmd]
        if '-serial' in args:
            args[args.index('-serial')+1]='serial'
        with Path(cmd[0]).open('rb') as f:
            exe=hashlib.file_digest(f,'sha256').hexdigest()
        self.key=hashlib.sha256(json.dumps([exe,args,os.getenv('PROCESSOR_IDENTIFIER')]).encode()).hexdigest()
        present=self.present()
        if self.loading and not present:
            # Interrupted before save or after consumption. Never claim a clean resume.
            self.path.unlink()
            self.loading=False
            raise RuntimeError('未找到完整的休眠状态，已保留磁盘检查标记，请重试启动')
        if present:
            if not self.loading or self.disabled or self.path.read_text()!=self.key:
                raise ValueError('休眠配置不匹配，请恢复原来的 QEMU、硬件和显示设置')
            cmd.extend(['-loadvm',self.tag,'-S'])

    def present(self):
        info=json.loads(disk_op(self.tool,'info','-f','qcow2','--output=json',self.user))
        return any(x.get('name')==self.tag and x.get('vm-state-size',0)>0 for x in info.get('snapshots',[]))

    def start(self,send):
        if self.disabled or self.loading or self.saving:
            return
        if shutil.disk_usage(self.user.parent).free < self.required:
            self.notice='保存休眠需要至少内存容量加 1 GiB 的可用空间'
            return
        # Keep the original key file readable by earlier launchers.
        if self.screen:
            with tempfile.TemporaryDirectory(dir=self.user.parent) as tmp:
                meta=Path(tmp)/'display.json'
                with meta.open('x',encoding='utf-8') as stream:
                    json.dump(dict(Key=self.key,Screen=self.screen,Backend=self.backend),stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                meta.replace(self.display_path)
        with self.path.open('x') as f:
            f.write(self.key)
            f.flush()
            os.fsync(f.fileno())
        self.saving=True
        self.notice='正在保存内存和设备状态，请勿关闭 QEMU'
        self.issue(send,'save','savevm '+self.tag)

    def issue(self,send,step,command):
        self.expected='sleep-'+step
        if send('human-monitor-command',{'command-line':command},self.expected) is False:
            self.expected=None
            self.notice='休眠控制通道中断，保留标记和暂停状态，请检查日志'

    def receive(self,msg,send):
        if msg.get('id')=='qmp_capabilities' and 'return' in msg and self.loading and not self.expected:
            self.expected='sleep-status'
            if send('query-status',None,self.expected) is False:
                self.notice='恢复前无法确认暂停状态，保留恢复点'
            return
        if not self.expected or msg.get('id')!=self.expected:
            return
        step=self.expected
        self.expected=None
        if step=='sleep-status':
            if (msg.get('return') or {}).get('status') not in ('paused','prelaunch'):
                self.notice='恢复前未确认暂停状态，保留恢复点'
                return
            self.issue(send,'remove','delvm '+self.tag)
            return
        if step=='sleep-verify':
            import re
            if 'error' not in msg and re.search(r'(?m)^\s*(?:--|\d+)\s+'+re.escape(self.tag)+r'\s+[1-9]',str(msg.get('return',''))):
                self.saved=send('quit') is not False
                if not self.saved:
                    self.notice='已确认快照，退出指令发送失败，请检查日志'
            else:
                self.notice='无法确认内存快照，保持暂停，请检查日志'
                print(self.notice,msg)
            return
        error=msg.get('error') or str(msg.get('return','missing')).strip()
        if step=='sleep-remove':
            if error:
                self.notice='无法清理恢复点，保持暂停，请关闭窗口后重试'
                print(self.notice,error)
                return
            self.path.unlink(missing_ok=True)
            self.loading=False
            self.expected='sleep-cont'
            if send('cont',None,self.expected) is False:
                self.notice='恢复运行指令未送达，请检查控制通道'
        elif step=='sleep-cont':
            if 'return' in msg:
                self.notice=''
                print('已恢复休眠会话')
            else:
                self.notice='恢复运行未确认，请检查暂停状态'
            send('query-status')
        elif step=='sleep-save':
            if error:
                self.saving=False
                self.path.unlink(missing_ok=True)
                self.notice='当前设备不支持保存，虚拟机仍暂停，可继续运行。'+str(error)[:160]
                print(self.notice)
                return
            self.issue(send,'verify','info snapshots')


class LiveADB:
    """Per-process ADB transport. Never restart the global server or select a USB device."""
    def __init__(self, endpoint, prepare, stop, task, pid, direct):
        self.endpoint = endpoint
        self.prepare = prepare
        self.stop = stop
        self.task = task
        self.pid = pid
        self.usb_note=''
        self.cpu_status=''
        self.sync_note=''
        self.direct = False
        self.events = queue.Queue()
        self.busy = ''
        self.note = '尚未检测' if endpoint else '未开启 · 可在本次运行中启用'
        self.forward = None
        self.next_check = time.monotonic()+5
        if endpoint and direct:
            self.enable_direct()

    def enable_direct(self):
        if not self.direct and not self.stop.is_set():
            self.direct=True
            threading.Thread(target=direct_worker,args=(*self.endpoint,self.stop,self.task,self.pid,self),daemon=True).start()

    def start(self, action):
        if self.busy or self.stop.is_set():
            return False
        self.busy=action
        if action=='repair':
            self.note='正在重连当前虚拟机…' if self.endpoint else '准备并校验 Android 平台工具…'
        threading.Thread(target=self.worker,args=(action,),daemon=True).start()
        return True

    def worker(self,action):
        result='ADB 未连接，请重试'
        ok=False
        try:
            if not self.endpoint:
                tool=self.prepare()
                self.events.put(('forward',tool,False))
                return
            tool,addr=self.endpoint
            def call(*args):
                if self.stop.is_set():
                    raise InterruptedError()
                p=subprocess.run([tool,*args],capture_output=True,text=True,errors='replace',timeout=5)
                return p.returncode, (p.stdout+' '+p.stderr).strip()
            if action=='repair' and not (Path(str(self.task)+'.inbox')/'request').exists():
                call('disconnect',addr)
            if action!='check' or self.note.startswith(('尚未检测','未连接','设备离线')):
                call('connect',addr)
            # A successful boot query also confirms the transport. Keep explicit
            # state checks for repair, power and failed probes.
            checked = None
            if action == 'check' and self.note == '已连接 · Android 已就绪':
                checked = call('-s',addr,'shell','getprop','sys.boot_completed')
            if checked and checked[0] == 0:
                rc,state = 0,'device'
            else:
                rc,state=call('-s',addr,'get-state')
            if 'unauthorized' in state.lower():
                result='未授权 · 请解锁 Android，允许 USB 调试后重试'
            elif 'offline' in state.lower():
                result='设备离线 · 点击修复 ADB 重新连接'
            elif rc or state!='device':
                result='未连接 · 检查 Android 开发者选项中的调试授权及 adbd 服务'
            else:
                rc,boot=checked or call('-s',addr,'shell','getprop','sys.boot_completed')
                if rc or boot!='1':
                    result='已连接 · 等待 Android 完成启动'
                elif action=='power':
                    rc,out=call('-s',addr,'shell','svc','power','shutdown')
                    ok=not rc and not out
                    result='Android 已接收关机命令' if ok else 'Android 未确认关机命令'
                else:
                    ok=True
                    result='已连接 · Android 已就绪'
        except subprocess.TimeoutExpired:
            result='ADB 响应超时，请重试'
        except Exception as exc:
            result='平台工具准备失败，请检查网络并重试' if not self.endpoint else 'ADB 调用失败，请检查平台工具'
            print(result,type(exc).__name__)
        self.events.put((action,result,ok))

    def poll(self,msg,send,ready):
        now=time.monotonic()
        if self.forward and (msg.get('id')=='adb-forward' or now>self.forward[2]):
            tool,addr,_=self.forward
            self.forward=None
            self.busy=''
            if msg.get('id')=='adb-forward' and msg.get('return')=='':
                self.endpoint=tool,addr
                self.start('repair')
            else:
                self.note='无法添加本机端口，请检查 QEMU 网络后重试'
        try:
            action,result,ok=self.events.get_nowait()
        except queue.Empty:
            return None
        if action=='forward':
            import socket
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0))
                addr='127.0.0.1:'+str(sock.getsockname()[1])
            if ready and send('human-monitor-command',{'command-line':'hostfwd_add net0 tcp:'+addr+'-:5555'},'adb-forward'):
                self.forward=result,addr,now+8
                self.note='正在建立本机端口…'
            else:
                self.busy=''
                self.note='QEMU 控制通道不可用，无法添加端口'
            return None
        self.busy=''
        self.note=result
        self.next_check=now+15
        if action=='repair' and self.endpoint:
            self.enable_direct()
        if action=='power':
            return ok
        return None


class USBStatus:
    """Read the live USBDevice.attached property, not DeviceState.realized."""
    def __init__(self,config):
        self.targets=[(key,label,config[key].lower()) for key,label in
                      [('CameraID','摄像头'),('BluetoothID','蓝牙')] if config.get(key)]
        self.data={}
        self.next=0
        self.seq=0
        self.waiting={}

    def poll(self,now,send):
        if self.waiting and not self.retried and 5<=now-self.sent<15:
            self.retried=True
            for token,key in list(self.waiting.items()):
                if key in ('CameraID','BluetoothID'):
                    if send('qom-get',{'path':'/machine/peripheral/gb'+key,'property':'attached'},token+'-retry'):
                        self.waiting[token+'-retry']=key
        if not self.targets or now<self.next:
            return
        self.next=now+20
        self.seq+=1
        self.waiting.clear()
        self.retried=False
        self.sent=now
        queries=[(key,'qom-get',{'path':'/machine/peripheral/gb'+key,'property':'attached'})
                 for key,_,_ in self.targets]
        if self.seq%2==0:queries.reverse()
        queries.extend((key,'human-monitor-command',{'command-line':cmd})
                       for key,cmd in [('host','info usbhost'),('bus','info usb')])
        for key,command,args in queries:
            token='usb-'+key+str(self.seq)
            if send(command,args,token):
                self.waiting[token]=key
            else:
                self.data[key]=(now,None,'控制通道断开')

    def receive(self,msg,now):
        token=msg.get('id')
        if not isinstance(token,str):
            return
        key=self.waiting.pop(token,None)
        if not key:
            return
        value=msg.get('return')
        hint=''
        if 'error' in msg:
            err=msg['error']
            hint={'DeviceNotFound':'设备对象未找到','CommandNotFound':'查询不支持'}.get(
                err.get('class') if isinstance(err,dict) else '', 'QEMU 拒绝查询')
            value=None
        elif key in ('host','bus'):
            import re
            if not isinstance(value,str) or re.match(r'(?i)^\s*(?:command .*not available|unknown command|error:|not supported)',value):
                value=None
                hint='列表不可用'
        elif type(value) is not bool:
            value=None
            hint='状态格式异常'
        # A delayed failure must not discard a live retry for this device.
        if value is None and key in self.waiting.values():
            return
        self.waiting={k:v for k,v in self.waiting.items() if v!=key}
        self.data[key]=(now,value,hint)

    def summary(self,now):
        import re
        def recent(key):
            tick,data,hint=self.data.get(key,(0,None,'等待查询'))
            if key in self.waiting.values() and now-self.sent>=5:
                if any(k.endswith('-retry') and v==key for k,v in self.waiting.items()) and now-self.sent<15:
                    return None,'查询重试中'
                return None,'查询超时'
            if key in self.data and now-tick>=30:
                return None,'状态已过期'
            return data,hint
        host,host_hint=recent('host')
        bus,_=recent('bus')
        result=[]
        for key,label,vid in self.targets:
            seen='主机'+host_hint if host is None else ('主机可见' if 'usb device '+vid in host.lower() else '主机未列出')
            attached,hint=recent(key)
            if attached is not None:
                state='已挂接客体 USB 总线' if attached else '未挂接'
            elif bus and re.search(r'(?m)^\s*Device [^\n]*, ID: gb'+key+r'\s*$',bus):
                state='已挂接客体 USB 总线（列表核实）'
            elif bus is not None and re.search(r'(?m)^\s*Device .*?, ID: ',bus):
                state='总线列表未见设备 · '+hint
            else:
                state='挂接未知 · '+hint
            result.append(label+' '+vid.upper()+' · '+seen+' · '+state)
        return '\n'.join(result)


class SerialTail:
    """Per-session append log. Periodically recheck even on stale file metadata."""
    def __init__(self, path):
        self.path = path
        self.signature = None
        self.refresh = 0

    def read_changes(self, now):
        info = self.path.stat()
        signature = (info.st_size, info.st_mtime_ns, info.st_ino)
        if signature == self.signature and now < self.refresh:
            return b''
        with self.path.open('rb') as stream:
            stream.seek(max(0, info.st_size - 131072))
            data = stream.read(131072)
        self.signature = signature
        self.refresh = now + 5
        return data


def monitor(proc, control, serial, report, guest=None, sleep=None, live=None, usb=None):
    """QMP uses the child pipes only. No TCP listener and no forced shutdown."""
    tail = SerialTail(serial)
    meter = ProcessMeter()
    messages = queue.Queue()
    closing = threading.Event()
    clean = threading.Event()
    acknowledged = threading.Event()

    def reader():
        for line in proc.stdout:
            try:
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    continue
                if msg.get('event') == 'SHUTDOWN':
                    closing.set()
                    data = msg.get('data') or {}
                    if isinstance(data, dict) and data.get('guest') is True and data.get('reason') == 'guest-shutdown':
                        clean.set()
                    else:
                        clean.clear()
                if msg.get('id') == 'system_powerdown' and 'return' in msg:
                    acknowledged.set()
                messages.put(msg)
            except ValueError:
                continue
    channel = threading.Thread(target=reader, daemon=True)
    channel.start()
    start = last = last_poll = time.monotonic()
    requested = None
    pending = ''
    state = '连接中'
    panic = ''
    stage = '等待串口输出'
    ready = False
    disconnected = False
    timed_out = False

    preview = False
    frame_requested = False
    last_view = 0
    capture = 0
    snap = None
    if control:
        snap = control.with_suffix('.frame')
    resumed = bool(sleep and sleep.loading)
    ready_seconds = 0
    stage_rank = 0
    power_note = ""
    await_check = False
    def send(name, arguments=None, ident=None):
        nonlocal ready, disconnected, pending
        if disconnected or closing.is_set():
            return False
        try:
            request(proc, name, arguments, ident)
            return True
        except (OSError, ValueError) as err:
            disconnected, ready, pending = True, False, ''
            if not closing.wait(.25) and proc.poll() is None:
                print('QMP 写入已断开，继续监测虚拟机，请从客体内关机。', err)
            return False

    while proc.poll() is None:
        now = time.monotonic()
        try:
            try:
                msg = messages.get(timeout=.25)
            except queue.Empty:
                msg = {}
            if usb:
                usb.receive(msg,now)
            if live:
                handled=live.poll(msg,send,ready)
                if pending and await_check and not live.busy and handled is None:
                    await_check=False
                    live.start('power')
                if handled is not None and pending:
                    if handled:
                        acknowledged.set()
                        power_note='已向 Android 发送正常关机命令'
                    elif send('system_powerdown'):
                        power_note='ADB 未确认，已发送电源按键，请在虚拟机内确认关机'
                    else:
                        pending=''
                        power_note='两个通道均未确认，请在虚拟机内关机'
            if sleep:
                sleep.receive(msg,send)
            if 'QMP' in msg:
                send('qmp_capabilities')
            if msg.get('id') == 'qmp_capabilities' and 'return' in msg:
                ready = not disconnected
                if not sleep or not sleep.loading:
                    send('query-status')
            if msg.get('id') == 'query-status' and 'return' in msg:
                state = msg['return']['status']
            if msg.get('event') in ('STOP','RESUME'):
                state = 'paused' if msg.get('event')=='STOP' else 'running'
            if msg.get('id')=='screendump':
                if 'return' in msg and preview and snap and snap.is_file():
                    try:
                        snap.replace(control.with_suffix('.png'))
                    except OSError:
                        pass
                elif preview:
                    preview=False
                    print('无法获取当前画面',msg.get('error',{}))
                capture=0
            if msg.get('id') == 'system_powerdown':
                if 'return' not in msg:
                    power_note='QEMU 拒绝了电源请求，请在虚拟机内关机'
                    print(power_note, msg)
                    pending = ''
            if control and not closing.is_set() and control.is_file() and (ready or (live and live.endpoint and disconnected)):
                action = control.read_text().strip()
                control.unlink(missing_ok=True)
                if sleep and (sleep.loading or sleep.saving):
                    continue
                if action=='adb-repair' and live and not pending and state=='running':
                    if not live.start('repair'):
                        print('ADB 操作正在进行')
                elif action=='hibernate' and sleep and state=='paused' and not pending:
                    sleep.start(send)
                elif action=='freeze' and state=='running' and not pending:
                    send('stop')
                elif action=='thaw' and state=='paused':
                    if sleep:
                        sleep.notice=''
                    send('cont')
                elif action in ('preview','hide-preview'):
                    preview=action=='preview'
                    frame_requested=preview
                    last_view=now
                    if not preview:
                        control.with_suffix('.png').unlink(missing_ok=True)
                elif action in ('shutdown','restart') and not pending:
                    acknowledged.clear()
                    await_check=bool(live and live.endpoint and live.busy=='check')
                    use_adb=live and live.endpoint and (live.busy=='check' or live.start('power'))
                    if use_adb or send('system_powerdown'):
                        pending, requested, timed_out = action, now, False
                        power_note='正在请求 Android 正常关机' if use_adb else '已发送电源按键，请在虚拟机内确认关机'
                        print(power_note, action)
                    else:
                        power_note='电源请求发送失败，请在虚拟机内关机'
            if pending and now-requested > 90:
                timed_out = True
                power_note="等待 90 秒超时，已取消自动重启，未强制断电"
                print('等待关机超时，请从客体系统中正常关机。' +
                      ('已取消自动重启。' if pending == 'restart' else ''))
                pending = ''
            if now-last >= 1:
                last = now
                if preview and snap:
                    pulse=control.with_suffix('.viewing')
                    if pulse.is_file():
                        pulse.unlink(missing_ok=True)
                        last_view=now
                        frame_requested=True
                    if now-last_view>15 or (capture and now-capture>10):
                        preview=False
                        control.with_suffix('.png').unlink(missing_ok=True)
                        print('预览已自动停止，虚拟机继续运行')
                if ready and not closing.is_set() and not pending and not (sleep and (sleep.saving or sleep.loading)):
                    if usb and state=="running":
                        usb.poll(now,send)
                    if preview and frame_requested and not capture and snap:
                        if send('screendump',{'filename':str(snap),'format':'png'}):
                            capture=now
                            frame_requested=False
                    elif now-last_poll>=5 and not capture:
                        last_poll=now
                        send('query-status')
                try:
                    log = tail.read_changes(now)
                    reason = panic_reason(log)
                    if reason and reason != panic:
                        panic = reason
                        print(reason, flush=True)
                    if panic:
                        stage = panic
                    else:
                        markers=[(b'Linux version','内核已加载'),(b'Initialized virtio_gpu','显示驱动已加载'),
                                 (b'Run /preinit','正在启动 Android'),(b'surfaceflinger','正在启动图形界面'),
                                 (b"ctl.start for 'bootanim'",'正在播放开机动画'),
                                 (b'GBRUNCH_DESKTOP_PROVISION','已收到桌面启动标记'),
                                 (b'sys.boot_completed=1','系统启动完成')]
                        for rank,(key,text) in enumerate(markers,1):
                            if rank>stage_rank and key in log:
                                stage_rank,stage=rank,text
                        if guest and guest.get('boot'):
                            stage_rank,stage=7,'系统启动完成'
                        if not stage_rank and log:
                            stage='固件启动中'
                except OSError:
                    pass
                if live and live.endpoint and not pending and state=='running' and not live.busy and now>=live.next_check:
                    live.start('check')
                if not ready_seconds and not panic and (stage_rank == 7 or (live and live.note == '已连接 · Android 已就绪')):
                    ready_seconds = max(1, int(now-start))
                label={'running':'运行中','paused':'已暂停','shutdown':'关机中'}.get(state,state)
                if pending:
                    label='等待正常关机后重启' if pending=='restart' else '等待正常关机'
                if panic:
                    label='客体内核崩溃'
                note = stage
                if not pending and not panic and (timed_out or disconnected):
                    label = '控制通道断开' if disconnected else '等待关机超时'
                    note = stage + '。请在客体系统内关机，未强制结束进程。'
                if not panic and stage_rank<6 and now-start>180 and not pending and state=='running':
                    note+=' · 等待超过 3 分钟，可开启画面预览并检查串口日志'
                if sleep and sleep.notice:
                    note=sleep.notice
                available=not panic and not pending and state=='running' and not (sleep and (sleep.loading or sleep.saving))
                adb_active=bool(live and live.busy in ('power','repair'))
                usb_note=usb.summary(now) if usb else ''
                if live:
                    live.usb_note=usb_note
                report(label, USBStatus=usb_note, PowerNote=(power_note+' · 剩余 '+str(max(0,90-int(now-requested)))+' 秒' if pending else power_note),
                       ADBStatus=(live.note+(' · '+live.sync_note if live.sync_note else '')) if live else '', ADBAddress=live.endpoint[1] if live and live.endpoint else '',
                       ADBDirect=bool(live and live.direct), ADBBusy=adb_active,
                       CanRepair=bool(live and available and not live.busy and (ready or live.endpoint)),
                       CanShutdown=bool(available and not adb_active and (ready or (live and live.endpoint))),
                       CanSleep=bool(sleep and not (sleep.disabled or sleep.saving or sleep.loading)), VM=True, Frozen=state=='paused', Preview=preview, Desktop=stage_rank>=6 and not panic,
                       DataUsage=(guest or {}).get('usage',''), Renderer=(guest or {}).get('renderer',''), PID=proc.pid, IOThread=bool((guest or {}).get('thread')),Resumed=resumed, ReadySeconds=ready_seconds, Elapsed=int(now-start), Boot=note,
                       CanPower=ready and available and not adb_active, **meter.sample(proc,now))
        except (OSError, ValueError) as err:
            if proc.poll() is None:
                print('控制通道提示', err)
                time.sleep(1)
    # A QMP event may be queued just before exit. Let the pipe drain first.
    channel.join(timeout=2)
    if proc.returncode:
        if serial is not None:
            try:
                with (serial.parent/'qemu.log').open('rb') as log:
                    log.seek(max(0, os.fstat(log.fileno()).st_size - 4096))
                    check_accelerator_error(log.read(4096))
            except OSError:
                pass
        raise RuntimeError(f'QEMU 异常退出，代码 {proc.returncode}。再次启动前将检查磁盘。')
    if sleep and sleep.saved:
        if not sleep.present():
            raise RuntimeError('无法核实休眠镜像，已保留检查标记')
        return 'saved'
    if channel.is_alive() or not clean.is_set():
        raise UnconfirmedShutdown('未收到客体正常关机确认，保留磁盘检查标记，取消自动重启。')
    return pending == 'restart' and acknowledged.is_set() and time.monotonic()-requested <= 90


def check_gpu_plan(cmd, tcg):
    def values(option):
        return [cmd[i+1] for i, name in enumerate(cmd[:-1]) if name == option]
    if values('-accel') != ['tcg' if tcg else 'whpx']:
        raise ValueError('上游 CPU 加速方式与选择不一致')
    displays = values('-display')
    if (len(displays) != 1 or displays[0].split(',')[0] not in ('sdl','gtk')
            or 'gl=on' not in displays[0].split(',')
            or not any(d.split(',')[0]=='virtio-gpu-gl-pci' and 'addr=02.0' in d.split(',')
                       for d in values('-device'))):
        raise ValueError('未收到完整 VirGL / OpenGL 参数，停止启动')


def xsave_cmdline(line):
    # Linux 6.12 x86 feature 10*32+1 is XSAVEC. Keep XSAVE and AVX enabled.
    if any(x == 'noxsave' or x.startswith('clearcpuid=') for x in line.split()):
        raise ValueError('已有冲突的 XSAVE 启动参数，保留原配置')
    return line.rstrip() + ' noxsaves clearcpuid=321'


def guest_cpu_status(cmd):
    cpu=cmd[cmd.index('-cpu')+1].split(',') if '-cpu' in cmd else []
    flags=[x for x in cpu if x in ('vmx=off','svm=off','vmx=on','svm=on','+svm','-svm','+vmx','-vmx')]
    return 'QEMU 嵌套参数 · '+(', '.join(flags) or '未明确设置，请核对客体指令与 KVM')


def media_devices(cmd,cfg):
    if cfg.get('HostPointer') and '-display' in cmd:
        pos=cmd.index('-display')+1
        opts=cmd[pos].split(',')
        if opts[0]=='sdl':
            cmd[pos]=','.join([x for x in opts if not x.startswith('show-cursor=')]+['show-cursor=on'])
        else:
            print('宿主指针只适用于 SDL，当前使用原有显示配置')
    import re
    if cfg.get('Microphone') and not cfg.get('NoAudio'):
        if '-audiodev' not in cmd or cmd[cmd.index('-audiodev')+1]!='dsound,id=audio0' or 'usb-audio,audiodev=audio0,bus=xhci.0' not in cmd:
            raise ValueError('上游声卡已变化，请关闭实验麦克风后重试')
        i=cmd.index('usb-audio,audiodev=audio0,bus=xhci.0')
        cmd[i:i+1]=['ich9-intel-hda,id=gbhda','-device','hda-duplex,bus=gbhda.0,audiodev=audio0']
        print('已请求 HDA 双向音频，需 Windows 麦克风许可和 Android 声卡驱动')
    ids=set()
    for name in ('CameraID','BluetoothID'):
        ident=cfg.get(name)
        if not ident:
            continue
        if ident.lower() in ids:
            raise ValueError('USB 设备编号重复')
        ids.add(ident.lower())
        if not re.fullmatch('[0-9A-Fa-f]{4}:[0-9A-Fa-f]{4}',ident) or '0000' in ident.split(':'):
            raise ValueError('请填写 USB 设备 VID:PID')
        vid,pid=ident.split(':')
        opts=subprocess.run([cmd[0],'-device','usb-host,help'],capture_output=True,timeout=8)
        if opts.returncode or b'vendorid' not in opts.stdout+opts.stderr:
            raise ValueError('当前 QEMU 未提供 USB 透传，请清空 USB 设备编号后启动')
        cmd.extend(['-device','usb-host,bus=xhci.0,vendorid=0x'+vid+',productid=0x'+pid+',id=gb'+name])
        print('已请求 USB 设备透传，需确认客体实际识别',name,ident)


def request_nested(cmd,vendor=None):
    if cmd.count('-accel')!=1 or cmd[cmd.index('-accel')+1]!='whpx':
        print('嵌套虚拟化仅支持 WHPX，当前未请求')
        return
    if vendor is None:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
            vendor=winreg.QueryValueEx(key,'VendorIdentifier')[0]
    feature={'GenuineIntel':'vmx','AuthenticAMD':'svm'}.get(vendor)
    if not feature or cmd.count('-cpu')!=1:
        raise ValueError('无法确认嵌套虚拟化参数，请取消 Linux 终端实验选项')
    pos=cmd.index('-cpu')+1
    opts=cmd[pos].split(',')
    flags=('vmx','svm')
    cmd[pos]=','.join([s for s in opts if s.lstrip('+-').split('=')[0] not in flags]+
                      [x+('=on' if x==feature else '=off') for x in flags])
    print('WHPX 已请求',feature,'请通过 Android 诊断检查 /dev/kvm')


def attach_disk_thread(cmd):
    # Only touch an unambiguous managed virtio system disk.
    targets=[i+1 for i,x in enumerate(cmd[:-1]) if x=='-device'
             and cmd[i+1].split(',')[0]=='virtio-blk-pci' and 'drive=os' in cmd[i+1].split(',')]
    drives=[x for i,x in enumerate(cmd) if i and cmd[i-1]=='-drive' and x.startswith('if=none,id=os,format=qcow2,')]
    if len(targets)!=1 or len(drives)!=1 or 'iothread=' in cmd[targets[0]] or any('gbos_io' in x for x in cmd):
        print('未识别可分离的 VirtIO 系统盘，保留上游 I/O 配置')
        return False
    cmd[targets[0]]+=',iothread=gbos_io'
    cmd[1:1]=['-object','iothread,id=gbos_io']
    print('VirtIO 系统盘已请求独立 I/O 线程')
    return True


def configure_devices(cmd, cfg):
    if cfg.get('DiskThread'):
        cfg['_io_active']=attach_disk_thread(cmd)
    if cfg.get('Nested'):request_nested(cmd)
    import socket
    media_devices(cmd,cfg)
    if cfg.get('Tablet'):
        i = cmd.index('usb-mouse,bus=xhci.0')
        cmd[i] = 'usb-tablet,bus=xhci.0'
    if cfg.get('RNG'):
        cmd.extend(['-device','virtio-rng-pci'])
    if cfg.get('LocalTime'):
        cmd.extend(['-rtc','base=localtime'])
    if cfg.get('ExtraISO'):
        iso = Path(cfg['ExtraISO'])
        if not iso.is_absolute() or not iso.is_file() or iso.suffix.lower() != '.iso':
            raise ValueError('找不到只读 ISO 光盘，请检查路径或清空设置')
        cmd.extend(['-drive','media=cdrom,format=raw,readonly=on,file='+str(iso).replace(',',',,')])
    if cfg.get('Discard'):
        i = cmd.index('-drive')+1
        if not cmd[i].startswith('if=none,id=os,format=qcow2,'):
            raise ValueError('临时运行无法确认系统盘，已取消')
        cmd[i] += ',snapshot=on'
        print('临时运行，重启或关机将丢弃本次写入')
    if cfg.get('Offline'):
        if '-netdev' in cmd or cfg.get('Battery'):
            raise ValueError('离线模式与网络设备或电量模拟冲突')
        return
    if cfg.get('NIC') or cfg.get('MAC'):
        import re
        nic = cfg.get('NIC') or 'virtio-net-pci'
        mac = cfg.get('MAC')
        if nic not in ('virtio-net-pci','e1000e','rtl8139') or (mac and not re.fullmatch(r'(?i)[0-9a-f][26ae](:[0-9a-f]{2}){5}',mac)):
            raise ValueError('无效网卡或 MAC 地址')
        cmd[cmd.index('virtio-net-pci,netdev=net0')] = nic+',netdev=net0'+(',mac='+mac if mac else '')
    if cfg.get('DirectFiles') or cfg.get('Battery') or cfg.get('ProbeRenderer'):
        adb = cfg['ADB']
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port = sock.getsockname()[1]
        cmd[cmd.index('-netdev')+1] += f',hostfwd=tcp:127.0.0.1:{port}-:5555'
        return adb, f'127.0.0.1:{port}'


def tool_users(run):
    import re
    rc,out=run('shell','pm','list','users',timeout=3)
    ids=re.findall(r'UserInfo\{(\d+):',out)
    if rc or not ids:
        return '用户列表不可读'
    rows=[]
    for uid in ids[:6]:
        state='无记录'
        for flags,label in [((), '已安装'),(('-u',),'保留记录')]:
            rc,out=run('shell','pm','list','packages',*flags,'--user',uid,'io.gbos.companion',timeout=3)
            if rc or 'Exception' in out:
                state='无法查询'
                break
            if 'package:io.gbos.companion' in out.splitlines():
                state=label
                break
        rows.append(uid+' '+state)
    return '、'.join(rows)+('（仅列前 6 位）' if len(ids)>6 else '')


def crash_groups(logs,limit=8):
    """Keep only structured clues, never log messages, paths, or arguments."""
    import re
    groups={}
    name=None
    for line in logs.splitlines():
        if any(x in line for x in ('FATAL EXCEPTION:', '*** *** ***', 'Fatal signal ')):
            name=None
        match=re.search(r'(?:Process: |Cmdline: |>>> )([a-zA-Z0-9._:]+)',line)
        if match:
            name=match[1][:100]
            if '>>> ' not in line or name not in groups:
                groups.pop(name,None)
                groups[name]=[]
        if not name:
            continue
        clues=groups[name]
        if 'WlHostApplication/renderer should have been created' in line:
            clues.append('Wayland 渲染器创建失败')
        if 'java.lang.Runtime.nativeLoad(' in line:
            clues.append('原生库加载阶段')
        for marker in ('dlopen failed','cannot locate symbol','wrong ELF class','not accessible for the namespace','library not found','EGL_BAD_CONFIG','EGL_BAD_MATCH','VK_ERROR_INITIALIZATION_FAILED','VK_ERROR_INCOMPATIBLE_DRIVER'):
            if marker in line and marker not in clues:
                clues.insert(0,marker)
        code=re.search(r'AndroidRuntime\s*(?:\(\s*\d+\))?\s*:\s+([a-zA-Z][\w.]{2,60}): ([0-9]{1,4})\s*$',line)
        if code:
            clues.append(code[1]+' · 代码 '+code[2])
        for clue in re.findall(r'\b(?:SIG[A-Z]{3,10}|[\w.]+(?:Exception|Error)|lib[\w.+-]+\.so)\b',line):
            if clue not in clues:
                clues.append(clue[:100])
        frame=re.search(r'\bat ([\w.$]+)\(',line)
        if frame and not any(c.startswith('at ') for c in clues):
            clues.append('at '+frame[1][:120])
        if 'Abort message:' in line:
            for key in ('wayland','egl','vulkan','kvm','permission denied','assertion','dlopen'):
                if key in line.lower() and key not in clues:
                    clues.append(key)
    return [name+' · '+(' → '.join(clues[:12]) or '只有进程名，未捕获异常类型')
            for name,clues in reversed(list(groups.items())[-limit if limit else 0:])]


def startup_clues(log):
    """Only allowlisted driver/loader details, never full paths or message text."""
    import re
    keys=r'\b(?:EGL_[A-Z0-9_]+|VK_ERROR_[A-Z0-9_]+|GL_INVALID_[A-Z_]+|vkCreateInstance|vkCreateDevice|vkEnumeratePhysicalDevices|eglInitialize|eglChooseConfig|eglCreateContext|AHardwareBuffer_allocate|gbm_create_device|dlopen failed|cannot locate symbol|wrong ELF class|UnsatisfiedLinkError|not accessible for the namespace|no suitable device|permission denied|no compatible memory type|failed to create renderer|no physical devices|failed to initialize EGL|failed to load driver|failed to allocate|failed to import|unsupported format|DRM_FORMAT_[A-Z0-9_]+)\b'
    clues=[]
    for line in log.splitlines():
        found=re.findall(keys,line,re.I)
        libs=re.findall(r'\blib[\w.+-]{1,75}\.so\b',line)
        if not found and not (libs and re.search(r'not found|failed|cannot|error',line,re.I)):continue
        if 'not found' in line.lower():found.append('not found')
        item=' · '.join(dict.fromkeys((found+libs)[:6]))
        if item and item not in clues:clues.append(item)
    return clues[-10:]


def app_startup(shell,pkg,user,stamp):
    import re
    rc,listing=shell('cmd','package','list','packages','-U','--user',user,pkg)
    matches=re.findall(r'^package:'+re.escape(pkg)+r'\s+uid:(\d+)\s*$',listing,re.M)
    if rc or len(matches)!=1 or int(matches[0])//100000!=int(user):
        return ['启动日志 · 无法核对当前用户的应用 UID']
    rc,log=shell('logcat','-b','main','-b','system','-d','-T',stamp,'--uid='+matches[0],'-v','brief')
    if rc:return ['启动日志 · 无权读取或不支持 UID 筛选']
    clues=startup_clues(log)
    return ['启动日志 · '+x for x in clues] or ['启动日志 · 未见已知图形或链接错误' if log else '启动日志 · 无可读记录']


def vulkan_status(rc, output):
    prefix='Vulkan 设备枚举 · '
    if rc:
        return prefix+'命令失败或不支持'
    try:
        data=json.loads(output)
    except (ValueError,RecursionError):
        return prefix+'无法解析'
    devices=data.get('devices') if isinstance(data,dict) else data
    if not isinstance(devices,list):
        return prefix+'格式未知'
    if not devices:
        return prefix+'未发现设备'
    kinds=[]
    for dev in devices:
        if not isinstance(dev,dict):
            continue
        props=dev.get('properties',dev)
        if not isinstance(props,dict) or not isinstance(props.get('deviceName'),str) or not props['deviceName'].strip():
            continue
        if 'swiftshader' in props['deviceName'].lower():
            kinds.append('SwiftShader（软件）')
        elif props.get('deviceType') in (4,'VK_PHYSICAL_DEVICE_TYPE_CPU'):
            kinds.append('CPU（软件）')
        else:
            kinds.append('其他设备')
    return prefix+('、'.join(kinds[:4]) if kinds else '未识别设备信息')


def graphics_props(props):
    import re
    values=dict(re.findall(r'^\[(ro\.hardware\.egl|ro\.hardware\.vulkan|ro\.gfx\.angle\.supported)\]: \[([\w.-]{1,48})\]\s*$',props,re.M))
    return ['图形配置 · '+label+' · '+values.get(key,'未报告') for key,label in (
        ('ro.hardware.egl','EGL'),('ro.hardware.vulkan','Vulkan HAL'),('ro.gfx.angle.supported','ANGLE 支持声明'))]


def trial_exit(history,pkg,user,stamp,local):
    import re
    for record in re.split(r'ApplicationExitInfo\s+#?\d+:?',history)[1:]:
        ts=re.search(r'\btimestamp=(\d{13}|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3})\s',record)
        reason=re.search(r'\breason=(\d+)\s*\(([A-Za-z_ ]{1,40})\)',record)
        uid=re.search(r'\brealUid=(\d+)\b',record)
        if not ts or not reason or reason[1]=='10' or not uid or int(uid[1])//100000!=int(user):
            continue
        if not re.search(r'\bprocess='+re.escape(pkg)+r'\s',record):
            continue
        cutoff=stamp.replace('.','') if ts[1].isdigit() else local
        if cutoff and ts[1]>=cutoff:
            return '退出原因 · '+reason[2]
    return ''


def trial_process(shell,pkg,user):
    rc,pids=shell('pidof',pkg)
    if rc==1 and not pids:
        return '采样时未找到主进程'
    if rc or not pids:
        return '进程状态未知 · ADB 超时或执行失败'
    candidates=set(pids.split())
    rc,listing=shell('ps','-A','-o','UID,PID,NAME')
    if not rc:
        for row in listing.splitlines():
            fields=row.split()
            if len(fields)!=3:
                continue
            uid,pid,name=fields
            if pid in candidates and name==pkg and uid.isdecimal() and int(uid)//100000==int(user):
                return '采样时当前用户主进程仍在，需确认界面可用'
    return '进程状态未知 · 存在同名进程，无法确认属于当前用户'


def trial_hints(rows):
    evidence=' '.join(rows)
    hints=[]
    if 'Wayland 渲染器创建失败' in evidence:
        hints.append('Wayland 初始化失败。请在独立兼容性副本中复测 EGL 和 Vulkan，KVM 节点存在不代表图形初始化成功。')
    if 'wrong ELF class' in evidence or 'cannot locate symbol' in evidence:
        hints.append('检测到动态链接错误，请核对应用分包、系统 ABI 和原生库版本。')
    elif '原生库加载阶段' in evidence:
        hints.append('仅定位到原生库加载阶段，无法由此确定是架构不兼容还是应用自身退出。')
    return hints


def game_environment(shell,pkg,user):
    import re
    rows=[]
    rc,paths=shell('cmd','package','path','--user',user,pkg)
    if not rc:
        files=[p for p in paths.splitlines() if p.startswith('package:') and p.endswith('.apk')]
        if files:
            rows.append('安装组件 · '+str(len(files))+' 个 APK · 数量不能单独证明分包完整')
    rc,details=shell('dumpsys','package',pkg)
    match=re.search(r'\bprimaryCpuAbi=([a-zA-Z0-9_-]{1,32})(?=\s|$)',details) if not rc else None
    abi=match[1] if match and match[1]!='null' else ''
    rc,raw=shell('getprop','ro.product.cpu.abilist')
    supported=[x for x in raw.split(',') if re.fullmatch(r'[a-zA-Z0-9_-]{1,32}',x)] if not rc else []
    rows.append('游戏主 ABI · '+(abi or '未报告')+' · 系统声明 · '+(', '.join(supported) or '未知'))
    if abi and supported and abi not in supported:
        rows.append('应用主 ABI 不在系统声明列表，建议从官方渠道核对适用版本。')
    if abi.startswith('arm'):
        rc,bridge=shell('getprop','ro.dalvik.vm.native.bridge')
        rows.append('ARM 转译库 · '+('未知' if rc else '未声明' if bridge in ('','0') else '已声明，未验证执行能力'))
    return rows


def app_trial(mode,run):
    import re
    pkg={'trialTerminal':'com.android.virtualization.terminal','trialRoyale':'com.supercell.clashroyale'}[mode]
    def shell(*args,timeout=5):
        return run('shell',*args,timeout=timeout)
    rc,user=shell('am','get-current-user')
    if rc or not user.isdigit():
        return '无法确定当前 Android 用户'
    rc,activity=shell('cmd','package','resolve-activity','--brief','--user',user,
                      '-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-p',pkg)
    component=activity.splitlines()[-1] if activity else ''
    if rc or not re.fullmatch(re.escape(pkg)+r'/[a-zA-Z0-9_.]+',component):
        return '用户 '+user+' 未找到可启动入口，请确认应用已安装并启用'
    rows=['Android 诊断 · 用户 '+user+' · '+pkg]
    if mode=='trialTerminal':
        rc,kvm=shell('ls','/dev/kvm')
        rows.append('KVM · '+('缺少 /dev/kvm，Linux 虚拟机启动受阻' if rc and 'No such file' in kvm else
                             '节点存在，使用权限未验证' if not rc else '无法验证访问权限'))
    # Use the guest's own wall clock for Android's local-time exit records.
    if mode=='trialTerminal':
        rc,props=shell('getprop')
        if not rc:
            rows.extend(graphics_props(props))
        rows.append(vulkan_status(*shell('cmd','gpu','vkjson',timeout=5)))
    rc,clock=shell('date','+%s.%N_%Y-%m-%d_%H:%M:%S')
    stamp,_,wall=clock.partition('_')
    local=wall.replace('_',' ')+stamp[10:14] if re.fullmatch(r'\d{4}-\d\d-\d\d_\d\d:\d\d:\d\d',wall) else ''
    stamp=stamp[:14] if re.fullmatch(r'\d{10}\.\d{3,9}',stamp) else ''
    if rc or not re.fullmatch(r'\d{10}\.\d{3}',stamp):
        return '无法读取客体时间，未重启应用'
    rc,out=shell('am','start','-S','-W','--user',user,'-n',component,timeout=16)
    rows.append('已发起冷启动' if not rc and 'Status: ok' in out else '启动未确认，检查本次退出记录')
    time.sleep(10)
    rc,current=shell('am','get-current-user')
    if rc or current!=user:
        return '复测期间无法确认原 Android 用户，已停止读取应用信息'
    rows.append(trial_process(shell,pkg,user))
    rc,logs=shell('logcat','-b','crash','-d','-T',stamp,'-v','threadtime')
    targets=[x for x in crash_groups(logs,limit=None) if x.startswith((pkg+' · ',pkg+':'))] if not rc else []
    rows.extend(targets or ['本次未采集到目标崩溃栈' if not rc else '无法读取崩溃缓冲区'])
    rows.extend(app_startup(shell,pkg,user,stamp))
    rc,history=shell('dumpsys','activity','exit-info',pkg)
    if not rc:
        reason=trial_exit(history,pkg,user,stamp,local)
        if reason:rows.append(reason)
    if mode=='trialRoyale':
        rows.extend(game_environment(shell,pkg,user))
    elif any('Wayland 渲染器创建失败' in x for x in rows):
        if any('Vulkan 设备枚举 · 未发现设备' in x for x in rows):
            rows.append('未枚举到 Vulkan 设备。可在存储与恢复创建 Vulkan 副本并对照复测。')
        elif any('SwiftShader（软件）' in x for x in rows):
            rows.append('已枚举到 SwiftShader，不建议重复重建相同副本。请核对 EGL 和 Vulkan 初始化错误。')
    rows.extend(trial_hints(rows))
    return '\n'.join(rows)


def foreground_app(shell):
    import re
    rc,text=shell('dumpsys','activity','activities')
    if rc:
        return None
    match=re.search(r'(?:topResumedActivity|mResumedActivity|ResumedActivity)[^\n]*?\bu(\d+)\s+([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)/',text)
    return match.groups() if match else None


def layer_times(text):
    # SurfaceFlinger latency rows: desired, actual presentation, ready (ns).
    stamps=set()
    for row in text.splitlines():
        parts=row.split()
        if len(parts)==3 and all(x.isdecimal() and len(x)<=19 for x in parts):
            actual=int(parts[1])
            if 0<actual<2**63-1:
                stamps.add(actual)
    return sorted(stamps)


def frame_summary(stamps):
    import math
    stamps=sorted(set(stamps))
    gaps=sorted((b-a)/1e6 for a,b in zip(stamps,stamps[1:]))
    if len(gaps)<5:
        return '有效新帧不足。请保持画面运动后重试，静止画面或受限图层无法估算 FPS。'
    elapsed=(stamps[-1]-stamps[0])/1e9
    return (f'客体图层呈现 · {len(gaps)/elapsed:.1f} FPS · {len(stamps)} 帧 · 首尾间隔 {elapsed:.2f} 秒\n'
            f'帧间隔 P95 {gaps[math.ceil(.95*len(gaps))-1]:.1f} ms · 最长 {gaps[-1]:.1f} ms · 超过 50 ms 共 {sum(x>50 for x in gaps)} 次\n'
            '仅反映 Android 图层，未测量 Windows 显示帧率或输入延迟。')


def foreground_report(run,frames):
    import re,shlex
    def shell(*args):
        return run('shell',*args,timeout=3)
    target=foreground_app(shell)
    if not target:
        return '无法确认前台应用，请解锁并打开目标应用后重试'
    user,pkg=target
    rows=['Android 诊断 · 用户 '+user+' · '+pkg]
    if frames:
        rc,names=shell('dumpsys','SurfaceFlinger','--list')
        layers=[x.strip() for x in names.splitlines() if len(x)<400 and re.search(
            r'(?<![\w.])'+re.escape(pkg)+r'(?![\w.])',x) and 'SurfaceView' in x and not any(y in x for y in ('Background','Bounds','Container'))]
        if rc or not layers:
            return rows[0]+'\n未找到游戏 SurfaceView 图层，无法测量呈现帧率。'
        def sample(layer):
            rc,text=shell('dumpsys','SurfaceFlinger','--latency',shlex.quote(layer))
            return [] if rc else layer_times(text)
        choices=[(sample(x),x) for x in sorted(layers,key=lambda x:'BLAST' not in x)[:4]]
        # A stale SurfaceView can carry newer timestamps than the active game.
        if len(choices)>1:
            time.sleep(.5)
            moving=[]
            for old,name in choices:
                current=sample(name)
                if old and old[-1] in current and current[-1]>old[-1]:
                    moving.append((current,name))
            if not moving:
                return rows[0]+'\n多个图层均未检测到连续新帧，请保持画面运动后重试。'
            choices=moving
        prev,layer=max(choices,key=lambda x:x[0][-1] if x[0] else 0)
        if not prev:
            return rows[0]+'\n无法读取有效呈现时间戳，请检查图层支持情况。'
        new=[]
        for _ in range(8):
            time.sleep(.5)
            batch=sample(layer)
            if prev[-1] not in batch:
                return rows[0]+'\n图层已变化或采样出现缺口，请重试。'
            new.extend(x for x in batch if x>prev[-1])
            prev=batch
        if foreground_app(shell)!=target:
            return '采样期间切换了前台应用，已丢弃结果'
        return rows[0]+'\n'+frame_summary(new)

    def read(*args):
        rc,out=shell(*args)
        return '' if rc else out
    info=read('dumpsys','package',pkg)
    def field(key):
        m=re.search(r'\b'+key+r'=([\w.+-]{1,60})(?=\s|$)',info)
        return m[1] if m else '未知'
    abi=field('primaryCpuAbi')
    supported=read('getprop','ro.product.cpu.abilist').split(',')
    bridge=read('getprop','ro.dalvik.vm.native.bridge')
    rows.append('版本 '+field('versionName')+' · 目标 SDK '+field('targetSdk')+' · 主 ABI '+abi)
    rows.append('系统 ABI · '+(', '.join(supported) or '未知'))
    if abi not in ('未知','null') and supported[0] and abi not in supported:
        rows.append('主 ABI 不在系统声明列表，请核对应用架构及转译支持。')
    if abi.startswith('arm'):
        rows.append('ARM 转译库 · '+('未报告' if bridge in ('','0') else '已声明，兼容性仍需实测'))
    gpu=read('dumpsys','SurfaceFlinger')
    line=next((x.strip()[:200] for x in gpu.splitlines() if x.strip().startswith('GLES:')),'')
    rows.append(line or 'GLES · 无法读取')
    if any(x in line.lower() for x in ('swiftshader','llvmpipe','softpipe','software rasterizer')):
        rows.append('合成器使用软件渲染。检查 VirGL 配置和主机显卡驱动。')
    elif 'virgl' in line.lower():
        rows.append('合成器报告 VirGL，宿主机 GPU 负载仍需核实。')
    rows.extend(graphics_props(read('getprop')))
    rows.append(vulkan_status(*shell('cmd','gpu','vkjson')))
    rows.extend(x for x in crash_groups(read('logcat','-b','crash','-d','-t','800','-v','threadtime'),limit=None)
                if x.startswith((pkg+' · ',pkg+':')))
    if any('Wayland' in x for x in rows):
        rows.append('检测到历史 Wayland 异常。请在隔离副本中复测 EGL 与 Vulkan，并检查 KVM 可用性。')
    if any('原生库加载' in x for x in rows):
        rows.append('存在历史原生库加载异常，请核对完整分包、ABI 与系统转译能力。')
    if foreground_app(shell)!=target:
        return '诊断期间切换了前台应用，已丢弃结果'
    return '\n'.join(rows)


def android_report(adb,addr,mode="report"):
    import re
    def run(*args,timeout=4):
        try:
            p=subprocess.run([adb,'-s',addr,*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout)
            return p.returncode,(p.stdout if not p.returncode else p.stderr).strip()
        except (OSError,subprocess.TimeoutExpired):
            return -1,''
    if mode in ('frames','foreground'):return foreground_report(run,mode=='frames')
    if mode!="report":return app_trial(mode,run)
    def read(*args):
        rc,out=run('shell',*args)
        return '' if rc or 'SecurityException' in out else out
    user=read('am','get-current-user')
    if not user.isdigit():
        return '无法读取 Android 用户，请在活动中检查 ADB 授权'
    rows=['Android 诊断 · 用户 '+user,'Tools · '+tool_users(run)]
    for key,title in [('ro.product.cpu.abilist','ABI'),('ro.dalvik.vm.native.bridge','转译库')]:
        rows.append(title+' · '+(read('getprop',key)[:110] or '未报告'))
    caps=read('pm','list','features')
    features={x.split('=',1)[0] for x in caps.splitlines()}
    for feature in ('hardware.microphone','hardware.camera.any','software.virtualization_framework','hardware.bluetooth_le'):
        rows.append(feature+' · '+('已声明' if 'feature:android.'+feature in features else '未报告'))
    if 'feature:android.hardware.bluetooth_le' not in features and 'feature:android.hardware.bluetooth' not in features and any(f.startswith('feature:') for f in features):
        rows.append('蓝牙 · 系统未声明蓝牙与 BLE，旧版 VirGL 镜像可能已禁用蓝牙服务，单独挂接 USB 无法恢复服务')
    def check_node(*args):
        rc,out=run('shell',*args)
        if rc==0 and out:return '可见'
        if 'Permission denied' in out:return '权限不足'
        if 'No such file' in out:return '不存在'
        return '无法核实'
    kvm=check_node('ls','/dev/kvm')
    rows.append('客体 /dev/kvm · '+kvm)
    flags=read('cat','/proc/cpuinfo')
    ext=re.findall(r'\b(?:vmx|svm)\b',flags)
    rows.append('嵌套虚拟化指令 · '+(', '.join(sorted(set(ext))) if ext else '未见 VMX/SVM' if flags else '无法读取'))
    rows.append('普通 VM 声明 · '+(read('getprop','ro.boot.hypervisor.vm.supported') or '未知'))
    if kvm=='不存在':
        rows.append('Linux 终端缺少 KVM 设备，可改用「Android 命令行」执行 Android 命令')
    ids=read('for d in /sys/bus/usb/devices/*; do if [ -r "$d/idVendor" ] && [ -r "$d/idProduct" ]; then echo "$(cat "$d/idVendor"):$(cat "$d/idProduct")"; fi; done')
    pairs=sorted({x.upper() for x in ids.splitlines() if re.fullmatch('[a-fA-F0-9]{4}:[a-fA-F0-9]{4}',x)})
    rows.append('Android USB 编号 · '+('、'.join(pairs[:24]) or '未读到或无权限'))
    rows.append('视频节点 · '+check_node('ls','/dev/video*'))
    rc,pcm=run('shell','cat','/proc/asound/pcm')
    rows.append('录音 PCM · '+('权限不足' if rc and 'Permission denied' in pcm else '无法核实' if rc else '存在' if 'capture' in pcm else '未发现'))
    for pkg in ('com.supercell.clashroyale','com.android.virtualization.terminal'):
        dump=read('dumpsys','package',pkg)
        if not dump or 'Unable to find' in dump:continue
        selected=[]
        for key in ('versionCode','primaryCpuAbi','secondaryCpuAbi'):
            field=re.search(r'\b'+key+r'=([a-zA-Z0-9_-]+)',dump)
            if field:selected.append(key+'='+field[1])
        if selected:rows.append(pkg+' · '+'，'.join(selected))
    cam=re.search(r'Number of camera devices:\s*(\d+)',read('dumpsys','media.camera'))
    rows.append('摄像头数量 · '+(cam[1] if cam else '未知'))
    rows.append(next((x.strip()[:180] for x in read('dumpsys','SurfaceFlinger').splitlines() if 'GLES:' in x),'GLES · 未报告'))
    policy=read('dumpsys','media.audio_policy')
    inputs=sorted(set(re.findall(r'\bAUDIO_DEVICE_IN_(?:BUILTIN_MIC|USB_DEVICE|USB_HEADSET|WIRED_HEADSET|BACK_MIC)\b',policy)))
    rows.append('音频策略输入 · '+('、'.join(inputs) or '未报告'))
    logs=read('logcat','-b','crash','-d','-t','1200','-v','threadtime')
    rows.append('按进程列出最近崩溃（含包名）')
    rows.extend(crash_groups(logs) or ['无可读记录。复现闪退后立即重试。'])
    return '\n'.join(rows)


TOOLS_SHA='35f52879fcccb13460d0ac09207c43b68e4d08de050e64e073c851ac26d158b1'


def sync_guest(adb,addr,stop):
    import re,base64
    def shell(*args):
        if stop.is_set():
            raise InterruptedError()
        p=subprocess.run([adb,'-s',addr,'shell',*args],capture_output=True,text=True,errors='replace',timeout=6)
        return p.stdout.strip() if not p.returncode else ''
    user=shell('am','get-current-user')
    if not re.fullmatch('[0-9]{1,6}',user):
        return '无法识别当前 Android 用户'
    def path(package):
        raw=shell('pm','path','--user',user,package)
        return next((x[8:] for x in raw.splitlines() if re.fullmatch(r'package:/[a-zA-Z0-9_=+./~-]+/base\.apk',x)),None)
    current=path('io.gbos.companion')
    old=None if current else path('io.gbos.tools')
    if not current and not old:
        return '未安装 Tools，可在临时互传中安装'
    digest=shell('sha256sum',current or old).split()[:1]
    if not digest:
        return '无法核对 Tools，请手动安装'
    if current and digest==[TOOLS_SHA]:
        return 'Tools 0.6 已是最新'
    if old and digest!=['fc4d93d9c43545a634dd3146bb71554743cf7cb06cfd7f9759c11ec790646e52']:
        return '旧包未识别，请手动安装 Tools 0.6'
    if stop.is_set():
        return ''
    with tempfile.TemporaryDirectory() as directory:
        apk=Path(directory)/'companion.apk'
        apk.write_bytes(base64.b64decode(GBOS_TOOLS_B64,validate=True))
        return guest_tools(adb,addr,apk,automatic_user=user,stop=stop)


def guest_tools(adb, addr, payload, automatic_user=None, stop=None):
    import re
    if hashlib.sha256(payload.read_bytes()).hexdigest()!=TOOLS_SHA:
        return '内置 Guest Tools 校验失败，请重新解压完整安装包'
    def run(*args,timeout=6):
        p=subprocess.run([adb,'-s',addr,*args],capture_output=True,text=True,errors='replace',timeout=timeout)
        return p.returncode,(p.stdout+'\n'+p.stderr).strip()
    def explain(out):
        if 'unauthorized' in out.lower():
            return '请解锁虚拟机，在 Android 中允许调试，再点「修复 ADB」'
        if 'offline' in out.lower() or 'not found' in out.lower():
            return 'ADB 已离线，请在活动中修复 ADB'
        match=re.search(r'INSTALL_[A-Z_]+',out)
        code=match.group() if match else ''
        if 'signatures do not match' in out or 'signatures that do not match' in out or code=='INSTALL_FAILED_UPDATE_INCOMPATIBLE':
            return '安装不兼容，可能为签名冲突。'+code+'。当前用户 '+user+'，Tools 状态：'+users+'。已卸载时无需反复操作，请保留配对数据并反馈此信息。'
        if code=='INSTALL_FAILED_VERSION_DOWNGRADE':
            return '已有较新版本，请直接打开虚拟机内的 Guest Tools。'+code
        if code=='INSTALL_FAILED_INSUFFICIENT_STORAGE':
            return '请清理虚拟机内部存储后重试。'+code
        if code=='INSTALL_FAILED_USER_RESTRICTED' or 'SecurityException' in out:
            return 'Android 限制安装，请检查当前用户权限及虚拟机内的安装确认提示。'+code
        return code or '请确认 Android 已启动且允许调试，或通过共享页的浏览器地址手动安装'
    stage='检查当前用户'
    tmp='/data/local/tmp/gbos-'+os.urandom(10).hex()+'.apk'
    try:
        rc,user=run('shell','am','get-current-user')
        if rc or not re.fullmatch('[0-9]{1,6}',user):
            return stage+'失败。'+explain(user)
        if automatic_user is not None and user!=automatic_user:
            return '已切换用户，跳过 Tools 同步'
        users=tool_users(run) if automatic_user is None else user
        try:
            stage='传送安装包'
            rc,out=run('push',str(payload),tmp,timeout=15)
            if rc:
                return stage+'失败。'+explain(out)
            if automatic_user is not None and (stop.is_set() or run('shell','am','get-current-user')!=(0,user)):
                return '会话已变化，取消 Tools 同步'
            stage='安装 Guest Tools'
            rc,out=run('shell','pm','install','-r','--user',user,tmp,timeout=40)
            if rc or 'Success' not in out.splitlines():
                return stage+'失败。'+explain(out)
        finally:
            try: run('shell','rm','-f',tmp,timeout=3)
            except (OSError,subprocess.SubprocessError): pass
        stage='核对安装结果'
        rc,path=run('shell','pm','path','--user',user,'io.gbos.companion')
        if rc or not path.startswith('package:') or run('shell','am','get-current-user')!=(0,user):
            return '安装命令已完成，未确认当前用户可用。请检查 Android 当前用户及应用列表'
        base=next((x[8:] for x in path.splitlines() if re.fullmatch(r'package:/[a-zA-Z0-9_=+./~-]+/base\.apk',x)),None)
        if not base or run('shell','sha256sum',base)[1].split()[:1]!=[hashlib.sha256(payload.read_bytes()).hexdigest()]:
            return 'Android 报告已安装，但无法核实安装包内容。请在设置中检查 Guest Tools，未自动打开'
        if automatic_user is not None:
            return 'Tools 0.6 已同步，从 0.4 切换请重新配对'
        stage='打开 Guest Tools'
        rc,out=run('shell','am','start','-W','--user',user,'-n','io.gbos.companion/.Tools',timeout=10)
        if rc or 'Status: ok' not in out or 'Error:' in out:
            return '已安装，未确认打开。请在虚拟机应用列表手动打开 GBOS Guest Tools'
        return 'Guest Tools 已安装并打开，请在虚拟机内完成配对'
    except subprocess.TimeoutExpired:
        return stage+'超时，请先检查虚拟机内的提示和应用列表'
    except OSError:
        return stage+'失败，请检查 ADB 工具及临时目录'


def direct_file(adb, addr, inbox, pid):
    import re
    owner,mode,name=(inbox/'request').read_text(encoding='utf-8').splitlines()
    if owner!=str(pid) or not re.fullmatch(r'[\w][\w. -]{0,119}',name) or mode not in ('push','install','tools','report','console','trialTerminal','trialRoyale','frames','foreground'):
        raise ValueError('无效会话')
    def call(*args,timeout=8):
        return subprocess.run([adb,*args],capture_output=True,text=True,errors='replace',check=True,timeout=timeout).stdout.strip()
    if mode=='console':
        if os.name!='nt' or call('-s',addr,'get-state')!='device':
            return '请在 Windows 上确认 ADB 已授权'
        subprocess.Popen([adb,'-s',addr,'shell','-tt'],creationflags=subprocess.CREATE_NEW_CONSOLE,
                         close_fds=True,cwd=Path(adb).parent)
        return '已请求打开 Android 命令行，输入 exit 退出'
    if mode in ('report','trialTerminal','trialRoyale','frames','foreground'):
        return android_report(adb,addr,mode)
    if mode=='tools':
        return guest_tools(adb,addr,inbox/'payload')
    call('connect',addr)
    if call('-s',addr,'shell','getprop','sys.boot_completed')!='1':
        raise ValueError('尚未就绪')
    payload=inbox/'payload'
    if mode=='install':
        if not name.lower().endswith('.apk'):
            raise ValueError('安装文件类型错误')
        apk=inbox/'package.apk'
        payload.replace(apk)
        try:
            result=call('-s',addr,'install','-r',str(apk),timeout=65)
        except subprocess.CalledProcessError as exc:
            code=re.search(r'INSTALL_[A-Z_]+',(exc.stdout or '')+' '+(exc.stderr or ''))
            return 'Android 未安装 APK · '+(code[0] if code else '检查安装权限和应用兼容性')+'。安装 Guest Tools 请点专用按钮。'
        if 'Success' not in result.splitlines():
            raise ValueError('安装失败')
        return 'APK 已安装'
    import shlex
    def shell(*args,timeout=8):
        return call('-s',addr,'shell',shlex.join(args),timeout=timeout)
    user=shell('am','get-current-user')
    if not re.fullmatch('[0-9]{1,6}',user):
        raise ValueError('无法识别前台用户')
    folder='/storage/emulated/'+user+'/Download/GBOS'
    shell('mkdir','-p',folder)
    # Never publish a partial file or overwrite an existing download.
    tag=str(time.time_ns())
    temp=folder+'/.transfer-'+tag
    wanted=hashlib.sha256(payload.read_bytes()).hexdigest()
    try:
        call('-s',addr,'push',str(payload),temp,timeout=45)
        for i in range(2):
            dest=folder+'/'+name
            shell('mv','-n',temp,dest)
            if shell('sh','-c','if test -e "$1"; then echo exists; else echo moved; fi','gbos',temp)=='moved':
                break
            stem,ext=os.path.splitext(name)
            name=stem+'-'+tag+ext
        else:
            raise ValueError('文件重名')
    finally:
        try:
            shell('rm','-f',temp)
        except (OSError,subprocess.SubprocessError):
            pass
    try:
        actual=shell('sha256sum',dest,timeout=12).split()
        if not actual or actual[0]!=wanted:
            return '未通过内容校验，请勿使用该文件：'+dest
        if shell('am','get-current-user')!=user:
            return '传输时切换了 Android 用户，请检查原用户目录：'+dest
        shell('content','call','--user',user,'--uri','content://media','--method','scan_file','--arg',dest)
        for _ in range(4):
            listing=shell('content','query','--user',user,'--uri','content://media/external/file',
                          '--projection','_id:_size','--where',"_data='"+dest+"'")
            if re.search(r'\b_id=\d+',listing) and re.search(r'\b_size='+str(payload.stat().st_size)+r'\b',listing):
                return '已校验 · 文件 → 内部存储 → Download（下载）→ GBOS → '+name+'\n'+dest
            time.sleep(.5)
    except (OSError,subprocess.SubprocessError):
        pass
    return '文件已写入，未确认内容或系统索引。请在文件管理器按完整路径检查：'+dest


def direct_worker(adb,addr,stop,task,pid,live=None):
    checked=False
    inbox=Path(str(task)+'.inbox')
    try:
        while not stop.wait(.25):
            if live and not checked and not live.busy and live.note=='已连接 · Android 已就绪' and not inbox.exists() and globals().get('GBOS_TOOLS_B64'):
                checked=True
                live.sync_note='正在同步 Guest Tools'
                try:
                    live.sync_note=sync_guest(adb,addr,stop)
                except (OSError,ValueError,subprocess.SubprocessError):
                    live.sync_note='Tools 同步失败，请点安装重试'
                print(live.sync_note)
            if not (inbox/'request').exists() or (inbox/'result').exists():
                continue
            try:
                result=direct_file(adb,addr,inbox,pid)
                if live and result.startswith('Android 诊断'):
                    result+='\n'+live.cpu_status+'\n'+live.usb_note
                if live and result.startswith('Guest Tools 已安装并打开'):
                    checked=True
                    live.sync_note='Tools 0.6 已安装'
            except (ValueError,OSError,subprocess.SubprocessError) as exc:
                print('ADB 直传失败',type(exc).__name__)
                result='传输或安装失败，请在活动中修复 ADB，检查调试授权、剩余空间和安装包兼容性'
            try:
                (inbox/'response').write_text(result,encoding='utf-8')
                (inbox/'response').replace(inbox/'result')
            except OSError:
                return
    finally:
        try:
            subprocess.run([adb,'disconnect',addr],capture_output=True,timeout=5)
        except (OSError,subprocess.SubprocessError):
            pass


def data_usage(raw):
    for row in reversed(raw.splitlines()):
        fields=row.split()
        if len(fields)<6 or fields[-1]!='/data':
            continue
        try:
            total,used,free=map(int,fields[-5:-2])
        except ValueError:
            continue
        if 0<total<=2048*1024**2 and 0<=free<=total and 0<=used<=total:
            return f'可用 {free/1048576:.1f} GiB / 共 {total/1048576:.1f} GiB'
    return ''


def battery_worker(adb, addr, stop, guest=None, battery=True, keep_connection=False, probe=True):
    def call(*args):
        return subprocess.run([adb,*args], capture_output=True, timeout=8, text=True,
                              errors='replace', check=True).stdout.strip()
    changed = False
    try:
        connected = False
        for _ in range(90):
            if stop.wait(3):
                return
            try:
                if not connected:
                    call('connect',addr)
                boot = call('-s',addr,'shell','getprop','sys.boot_completed')
                connected = True
                if boot != '1':
                    continue
            except subprocess.SubprocessError:
                connected = False
                continue
            if guest is not None:
                guest['boot']=True
            if guest is not None and probe:
                try:
                    guest['usage']=data_usage(call('-s',addr,'shell','df','-k','/data'))
                except (OSError,subprocess.SubprocessError):
                    guest['usage']=''
                try:
                    output=call('-s',addr,'shell','dumpsys','SurfaceFlinger')
                    line=next((x.strip() for x in output.splitlines() if x.strip().startswith('GLES:')), '')
                    if line:
                        software=any(x in line.lower() for x in ('swiftshader','llvmpipe','softpipe','software rasterizer'))
                        guest['renderer']=('软件渲染 · ' if software else '客体报告 · ')+line[:220]
                        print(guest['renderer'])
                    else:
                        guest['renderer']='未获得渲染器信息，请检查客体授权'
                except subprocess.SubprocessError:
                    guest['renderer']='渲染器读取失败'
            if not battery:
                return
            for key, value in [('present',1),('ac',1),('level',100),('status',5)]:
                if stop.is_set():
                    return
                changed = True
                call('-s',addr,'shell','cmd','battery','set',key,str(value))
            status = call('-s',addr,'shell','dumpsys','battery').lower().splitlines()
            if {'level: 100','ac powered: true','status: 5','present: true'} <= {x.strip() for x in status}:
                print('已验证 Android 电量模拟，接电 100%')
                return
            call('-s',addr,'shell','cmd','battery','reset')
            print('无法验证电量，已请求重置模拟')
            return
        print('电量模拟超时，请确认客体 ADB 服务与授权')
    except (OSError, subprocess.SubprocessError) as err:
        if changed and not stop.is_set():
            try:
                call('-s',addr,'shell','cmd','battery','reset')
            except (OSError, subprocess.SubprocessError):
                pass
        print('电量模拟失败，重启客体可恢复',err)
    finally:
        try:
            if not keep_connection:
                call('disconnect',addr)
        except (OSError, subprocess.SubprocessError):
            pass


def launch_vm(root, args, tool, task, report, standard_xsave=False, hardware=None):
    folder = root/'prepared'
    virgl = 'virgl' in args
    marker = folder/('.unclean-virgl' if virgl else '.unclean')
    user = folder/('userdata-virgl.qcow2' if virgl else 'userdata.qcow2')
    base = folder/('base-virgl.qcow2' if virgl else 'base.qcow2')
    if virgl:
        for disk, parent in ((base,folder/'base.qcow2'), (user,base)):
            if not disk.exists() and disk == user:
                continue
            info = json.loads(disk_op(tool,'info','-f','qcow2','--output=json',disk))
            backing = info.get('backing-filename')
            if backing and (folder/backing).resolve()!=parent.resolve():
                raise ValueError('VirGL 磁盘依赖不匹配')
            if marker.exists():
                disk_op(tool,'check','-f','qcow2',disk)
    else:
        check_disks(folder, tool, marker.exists())
    if not user.exists():
        subprocess.run([tool,'create','-f','qcow2','-F','qcow2','-b',base.name,user.name],
                       cwd=folder,check=True,timeout=120)
    control = Path(task+'.power')
    while True:
        control.unlink(missing_ok=True)
        report('正在读取上游启动参数')
        dry = subprocess.run([*args, '--adb-port','0','--dry-run'], cwd=root, check=True,
                             stdout=subprocess.PIPE, encoding='utf-8', timeout=90)
        # Upstream may print patch notices before emitting its JSON plan.
        start = dry.stdout.find('{\n  "command"')
        plan = json.loads(dry.stdout[start:] if start >= 0 else dry.stdout)
        cmd = plan['command']
        if Path(plan['disk']).resolve()!=user.resolve() or Path(cmd[0]).name.lower()!='qemu-system-x86_64.exe':
            raise ValueError('上游命令不兼容，未启动虚拟机')
        if standard_xsave:
            if '-accel' not in cmd or cmd[cmd.index('-accel')+1]!='whpx' or cmd.count('-append')!=1:
                raise ValueError('标准 XSAVE 仅适用于 WHPX 内核启动')
            pos = cmd.index('-append')+1
            cmd[pos] = xsave_cmdline(cmd[pos])
            print('WHPX 标准 XSAVE 已请求，保留 AVX 和硬件加速')
        if virgl:
            check_gpu_plan(cmd, 'tcg' in args)
            print('已请求 VirGL 图形加速，实际 GPU 使用需在宿主机核实。')
        battery = configure_devices(cmd,hardware or {})
        session = folder/'logs'/('gbos-'+str(time.time_ns()))
        session.mkdir(parents=True)
        serial = session/'serial.log'
        cmd[cmd.index('-serial')+1]='file:'+str(serial).replace(',',',,')
        cmd += ['-qmp','stdio']
        print('会话日志', session)
        sleep=SleepImage(user,tool,cmd,hardware or {})
        with marker.open('w', encoding='utf-8') as dirty:
            dirty.write(session.name)
            dirty.flush()
            os.fsync(dirty.fileno())
        cpu_status=guest_cpu_status(cmd)
        print(cpu_status)
        print('CPU 加速器', cmd[cmd.index('-accel')+1] if '-accel' in cmd else '默认',
              '显示设备', next((x for x in cmd if x.startswith('virtio-gpu')), '默认'),
              '音频', '开启' if '-audiodev' in cmd else '关闭')
        with (session/'qemu.log').open('wb') as log:
            # Windows buffered stdin can re-flush a failed write during __exit__.
            with subprocess.Popen(cmd,cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                  stderr=log,bufsize=0) as proc:
                stop = threading.Event()
                guest = {'thread':bool((hardware or {}).get('_io_active'))}
                live=None
                if hardware and not hardware.get('Offline') and (battery or hardware.get('_adb_prepare')):
                    live=LiveADB(battery,hardware.get('_adb_prepare'),stop,task,proc.pid,hardware.get('DirectFiles'))
                    live.cpu_status=cpu_status
                if battery and (hardware.get('ProbeRenderer') or hardware.get('Battery')):
                    threading.Thread(target=battery_worker,args=(*battery,stop,guest,hardware.get("Battery",False),True,hardware.get("ProbeRenderer",False)),daemon=True).start()
                try:
                    restart = monitor(proc,control,serial,report,guest,sleep,live,USBStatus(hardware or {}))
                finally:
                    stop.set()
                    if live and live.endpoint and not live.direct:
                        try:
                            subprocess.run([live.endpoint[0],'disconnect',live.endpoint[1]],capture_output=True,timeout=4)
                        except (OSError,subprocess.SubprocessError):
                            pass
        if restart=='saved':
            print('休眠状态已保存，下次启动时恢复')
            return
        marker.unlink(missing_ok=True)
        if not restart:
            return
        report('已正常退出，重新启动中')


def check_mobile_virgl(folder,tool):
    for name,parent in [('base-virgl.qcow2','base.qcow2'),('userdata-virgl.qcow2','base-virgl.qcow2')]:
        disk = folder/name
        if not disk.exists():
            continue
        info = json.loads(disk_op(tool,'info','-f','qcow2','--output=json',disk))
        if not (folder/parent).is_file() or info.get('backing-filename',parent) != parent or info.get('data-file'):
            raise ValueError('仅支持迁移使用同目录相对依赖的 VirGL 磁盘')
        disk_op(tool,'check','-f','qcow2',disk)


def migration(root, target, tool, report):
    root = root.resolve()
    target = target.resolve()
    if target == root or root in target.parents or target in root.parents or target.exists():
        raise ValueError('迁移需要不同位置且目标 VM 目录不能已存在')
    if (root/'prepared/.unclean').exists() or (root/'prepared/.unclean-virgl').exists():
        raise ValueError('上次运行异常，请先启动完成磁盘检查并正常关机')
    target.parent.mkdir(parents=True,exist_ok=True)
    items = []
    for directory, dirs, files in os.walk(root, onerror=raise_walk):
        parent = Path(directory)
        if parent == root:
            dirs[:] = [d for d in dirs if d not in ('downloads','build','extracted')]
        if parent == root/'prepared' and 'logs' in dirs:
            dirs.remove('logs')
        for name in dirs+files:
            path=parent/name
            meta=path.lstat()
            if stat.S_ISLNK(meta.st_mode) or getattr(meta,'st_file_attributes',0)&0x400:
                raise ValueError('发现符号链接或目录联接，已停止')
            if name in files and path != root/'.busy':
                if not stat.S_ISREG(meta.st_mode):
                    raise ValueError('存在非普通文件')
                if path.suffix.lower()=='.qcow2' and path.relative_to(root).parts[0] not in ('snapshots','snapshots-virgl') and path.relative_to(root).as_posix() not in ('prepared/base.qcow2','prepared/userdata.qcow2','prepared/base-virgl.qcow2','prepared/userdata-virgl.qcow2'):
                    raise ValueError('附加磁盘暂不支持自动迁移')
                items.append((path,meta.st_size,meta.st_mtime_ns))
    total=sum(x[1] for x in items)
    if shutil.disk_usage(target.parent).free < total+1024**3:
        raise ValueError('目标空间不足，需要全部文件大小加 1 GiB 余量')
    report('只读检查源磁盘')
    check_disks(root/'prepared',tool,True)
    check_mobile_virgl(root/'prepared',tool)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.gbos-copy-') as tmp:
        stage=Path(tmp)/'VM'
        done=0
        last=0
        for src,size,modified in items:
            dst=stage/src.relative_to(root)
            dst.parent.mkdir(parents=True,exist_ok=True)
            source_hash=hashlib.sha256()
            dest_hash=hashlib.sha256()
            for check in (False,True):
                with (dst if check else src).open('rb') as reader:
                    out=None if check else dst.open('xb')
                    try:
                        while chunk:=reader.read(4*1024**2):
                            if check:
                                dest_hash.update(chunk)
                            else:
                                source_hash.update(chunk)
                                out.write(chunk)
                            done+=len(chunk)
                            if time.monotonic()-last>=.5:
                                report('迁移中 · 校验副本' if check else '迁移中 · 复制文件',
                                       Migration=True,Done=done,Total=total*2,Source=src.name)
                                last=time.monotonic()
                    finally:
                        if out:
                            out.close()
            if source_hash.digest()!=dest_hash.digest():
                raise ValueError('校验失败，原数据未修改')
        user=stage/'prepared/userdata.qcow2'
        if user.exists():
            info=json.loads(disk_op(tool,'info','--output=json',user))
            if info.get('backing-filename') and info['backing-filename']!='base.qcow2':
                # The copy now has a byte-identical base. Never modify the source overlay.
                disk_op(tool,'rebase','-u','-f','qcow2','-F','qcow2','-b','base.qcow2',user)
                disk_op(tool,'compare',root/'prepared/userdata.qcow2',user)
        report('正在验证目标磁盘依赖')
        check_disks(stage/'prepared',tool,True)
        check_mobile_virgl(stage/'prepared',tool)
        for src,size,modified in items:
            st=src.stat()
            if st.st_size!=size or st.st_mtime_ns!=modified:
                raise ValueError('复制期间源文件发生变化，已停止')
        if target.exists():
            raise ValueError('目标目录已被占用')
        stage.rename(target)


def raise_walk(error):
    raise error
