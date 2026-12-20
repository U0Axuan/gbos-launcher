import unittest
from unittest.mock import Mock,patch
import vmops as v

class Media(unittest.TestCase):
    def test_duplex_opt_in(self):
        cmd=['qemu','-audiodev','dsound,id=audio0','-device','usb-audio,audiodev=audio0,bus=xhci.0']
        orig=cmd.copy()
        v.media_devices(cmd,{})
        self.assertEqual(orig,cmd)
        v.media_devices(cmd,{'Microphone':True})
        self.assertIn('hda-duplex,bus=gbhda.0,audiodev=audio0',cmd)
        with self.assertRaises(ValueError):
            v.media_devices(['qemu'],{'Microphone':True})
    def test_camera_filter(self):
        for bad in ('0000:abcd','1234:0000','1234:5678,hostbus=1'):
            with self.assertRaises(ValueError):
                v.media_devices(['qemu'],{'CameraID':bad})
        cmd=['qemu']
        with patch('subprocess.run',return_value=Mock(returncode=0,stdout=b'vendorid',stderr=b'')):
            v.media_devices(cmd,{'CameraID':'1234:5678'})
        self.assertEqual(cmd[-1],'usb-host,bus=xhci.0,vendorid=0x1234,productid=0x5678,id=gbCameraID')
    def test_report(self):
        def command(cmd,**kwargs):
            self.assertEqual(cmd[:3],['adb','-s','selected'])
            out=''
            if 'get-current-user' in cmd:out='10'
            if 'features' in cmd:out='feature:android.software.virtualization_framework=1'
            if 'users' in cmd:out='UserInfo{0:a:0} UserInfo{10:b:0}'
            if 'packages' in cmd and '-u' in cmd:out='package:io.gbos.companion'
            if 'logcat' in cmd:out='Process: com.example, PID: 12\njava.lang.UnsatisfiedLinkError: secret'
            return Mock(returncode=0,stdout=out)
        with patch('subprocess.run',side_effect=command):
            report=v.android_report('adb','selected')
        for mark in ['software.virtualization_framework · 已声明','0 保留记录','10 保留记录','com.example','UnsatisfiedLinkError']:
            self.assertIn(mark,report)
        self.assertNotIn('secret',report)

    def test_crash_separation(self):
        rows=v.crash_groups('Cmdline: com.android.virtualization.terminal\nsignal 6 (SIGABRT)\nAbort message: wayland private-text\n#01 pc 00 /secret/libwayland_android_bridge.so\nFATAL EXCEPTION: main\nProcess: com.supercell.clashroyale, PID: 10\njava.lang.RuntimeException: secret\n at com.game.start(Game.java:42)')
        self.assertEqual(len(rows),2)
        self.assertIn('com.supercell.clashroyale',rows[0])
        self.assertIn('at com.game.start',rows[0])
        self.assertNotIn('SIGABRT',rows[0])
        self.assertIn('libwayland_android_bridge.so',rows[1])
        self.assertNotIn('secret',str(rows))
        self.assertNotIn('private-text',str(rows))

    def test_user_crashes(self):
        logs="""Cmdline: com.android.virtualization.terminal
signal 6 (SIGABRT)
Abort message: 'WlHostApplication/renderer should have been created.: ()'
FATAL EXCEPTION: main
Process: com.supercell.clashroyale, PID: 8099
E AndroidRuntime: gfsqezd.ay: 02
 at java.lang.Runtime.nativeLoad(Native Method)"""
        game,terminal=v.crash_groups(logs)
        self.assertIn('原生库加载阶段',game)
        self.assertIn('代码 02',game)
        self.assertIn('Wayland 渲染器创建失败',terminal)
        self.assertNotIn('Wayland',game)

    def test_nested_and_pointer(self):
        cmd=['qemu','-cpu','max,vmx=off,svm=off','-display','sdl,gl=on']
        self.assertIn('vmx=off, svm=off',v.guest_cpu_status(cmd))
        v.media_devices(cmd,{'HostPointer':True})
        self.assertEqual(cmd[-1],'sdl,gl=on,show-cursor=on')
        with patch('subprocess.run',return_value=Mock(returncode=0,stdout=b'vendorid',stderr=b'')):
            with self.assertRaises(ValueError):
                v.media_devices(cmd,{'CameraID':'abc1:0001','BluetoothID':'ABC1:0001'})

    def test_usb_layers(self):
        usb=v.USBStatus(dict(CameraID='17EF:482F',BluetoothID='8087:0032'))
        usb.poll(1,lambda *args:True)
        usb.receive({'id':'usb-host1','return':' USB device 17ef:482f\n USB device 8087:0032'},1)
        usb.receive({'id':'usb-bus1','return':'  Device 0.0, Port 1, Speed 480 Mb/s, Product Camera, ID: gbCameraID\r\n'},1)
        camera,bt=usb.summary(2).splitlines()
        self.assertIn('主机可见 · 已挂接',camera)
        self.assertIn('总线列表未见设备',bt)
        self.assertIn('挂接未知',usb.summary(34))
        usb.poll(34,lambda *args:True)
        usb.receive({'id':'usb-host2','return':'Command "info usbhost" is not available.'},34)
        self.assertIn('主机列表不可用',usb.summary(35))

    def test_attached_boolean_beats_list(self):
        u=v.USBStatus({'CameraID':'17EF:482F','BluetoothID':'8087:0032'})
        calls=[]
        u.poll(1,lambda *a:calls.append(a) or True)
        self.assertEqual(calls[0],('qom-get',{'path':'/machine/peripheral/gbCameraID','property':'attached'},'usb-CameraID1'))
        u.receive({'id':'usb-host1','return':' USB device 17ef:482f\n USB device 8087:0032'},1)
        self.assertIn('查询超时',u.summary(7))
        u.receive({'id':'usb-bus1','return':'Device 0.0, ID: gbCameraID'},7)
        u.receive({'id':'usb-CameraID1','return':False},7)
        u.receive({'id':'usb-BluetoothID1','return':True},7)
        a,b=u.summary(8).splitlines()
        self.assertIn('主机可见 · 未挂接',a)
        self.assertIn('已挂接客体',b)
        u.poll(22,lambda *a:True)
        u.receive({'id':'usb-CameraID1','return':True},23)
        u.receive({'id':'usb-CameraID2','error':{'class':'DeviceNotFound'}},23)
        u.receive({'id':'usb-bus2','error':{'class':'CommandNotFound'}},23)
        self.assertIn('设备对象未找到',u.summary(24))

class AppTrial(unittest.TestCase):
    @patch('vmops.time.sleep')
    def test_user_target(self,sleep):
        for mode,pkg in [('trialRoyale','com.supercell.clashroyale'),('trialTerminal','com.android.virtualization.terminal')]:
            def run(_,cmd,*a,**kw):
                if cmd=='am' and a[0]=='start':
                    self.assertIn('10',a)
                    self.assertEqual(a[-1],pkg+'/.Main')
                    return 0,'Status: ok'
                if cmd=='logcat':
                    self.assertIn('1797555555.123',a)
                    return 0,'Process: other.app\nSIGSEGV\nFATAL EXCEPTION: main\nProcess: '+pkg+'\ndlopen failed: cannot locate symbol private-text'
                return {'getprop':(0,'[ro.gfx.angle.supported]: [false]'),'am':(0,'10'),'cmd':(0,pkg+'/.Main'),'ls':(1,'No such file'),
                        'date':(0,'1797555555.123456789'),'pidof':(1,''),
                        'dumpsys':(0,'ApplicationExitInfo #0 timestamp=1797555555999 process='+pkg+' realUid=1010001 reason=4 (CRASH)')}[cmd]
            r=v.app_trial(mode,run)
            self.assertIn('cannot locate symbol',r)
            self.assertIn('退出原因 · CRASH',r)
            self.assertNotIn('other.app',r)
            self.assertNotIn('private-text',r)
            self.assertEqual('ANGLE 支持声明 · false' in r,mode=='trialTerminal')
            self.assertEqual('缺少 /dev/kvm' in r,mode=='trialTerminal')

    def test_wrong_component(self):
        run=Mock(side_effect=[(0,'10'),(0,'other/.Main')])
        self.assertIn('未找到',v.app_trial('trialRoyale',run))
        self.assertEqual(run.call_count,2)

    def test_retry_isolated(self):
        u=v.USBStatus(dict(CameraID='17EF:482F',BluetoothID='8087:0032'))
        send=Mock(return_value=True)
        u.poll(0,send)
        u.receive({'id':'usb-CameraID1','return':False},1)
        u.poll(6,send)
        self.assertEqual(send.call_count,5)
        u.receive({'id':'usb-BluetoothID1-retry','return':True},7)
        u.receive({'id':'usb-BluetoothID1','return':False},8)
        self.assertIn('未挂接',u.summary(9).splitlines()[0])
        self.assertIn('已挂接',u.summary(9).splitlines()[1])

    def test_nested_vendor(self):
        for vendor,flags in [('GenuineIntel','vmx=on,svm=off'),('AuthenticAMD','vmx=off,svm=on')]:
            cmd=['qemu','-accel','whpx','-cpu','max,vmx=off,-svm,pmu=off']
            v.request_nested(cmd,vendor)
            self.assertEqual(cmd[-1],'max,pmu=off,'+flags)
        cmd=['qemu','-accel','tcg','-cpu','max']
        v.request_nested(cmd,'GenuineIntel')
        self.assertEqual(cmd[-1],'max')

    def test_brief_code(self):
        for tag in ['E/AndroidRuntime( 8099):','E AndroidRuntime:','E AndroidRuntime  :']:
            row=v.crash_groups('Process: com.supercell.clashroyale, PID: 8099\n'+tag+' gfsqezd.ay: 02')[0]
            self.assertIn('代码 02',row)

    def test_startup_filters(self):
        pkg='com.supercell.clashroyale'
        run=Mock(side_effect=[(0,'package:'+pkg+' uid:1010234'),(0,'private/path/libthing.so: dlopen failed: cannot locate symbol SECRET\nVK_ERROR_DEVICE_LOST other private string')])
        report=str(v.app_startup(run,pkg,'10','1797555555.123'))
        self.assertIn('--uid=1010234',run.call_args.args)
        self.assertIn('libthing.so',report)
        self.assertIn('VK_ERROR_DEVICE_LOST',report)
        self.assertNotIn('private',report)
        self.assertNotIn('SECRET',report)
        run=Mock(return_value=(0,'package:'+pkg+' uid:10234'))
        v.app_startup(run,pkg,'10','1797555555.123')
        self.assertEqual(run.call_count,1)

class TrialRegression(unittest.TestCase):
    def test_guest_clock(self):
        pkg='com.android.virtualization.terminal'
        now='2026-12-20 20:40:00.123'
        row='ApplicationExitInfo #0:\n timestamp='+now+' pid=333 realUid=1010222 user=10\n process='+pkg+' reason=5 (CRASH NATIVE) status=6'
        def check(data):
            return v.trial_exit(data,pkg,'10','1797555555.123',now)
        self.assertEqual(check(row),'退出原因 · CRASH NATIVE')
        for bad in [row.replace('.123','.122'),row.replace('1010222','10222'),row.replace(pkg,pkg+':child'),row.replace('5 (','10 (')]:
            self.assertFalse(check(bad))
        self.assertEqual(check(row.replace('#0','0')),check(row))

    @patch('vmops.time.sleep')
    @patch('vmops.subprocess.run')
    def test_timeout_not_exit(self,run,sleep):
        pkg='com.supercell.clashroyale'
        def adb(args,**kw):
            cmd=args[4]
            if cmd=='pidof':raise v.subprocess.TimeoutExpired(args,5)
            out={'am':'10' if args[5]=='get-current-user' else 'Status: ok',
                 'cmd':pkg+'/.Main','date':'1797555555.123456789_2026-12-20_20:40:00',
                 'dumpsys':'ApplicationExitInfo #1: timestamp=2026-12-20 20:40:01.001 realUid=1010222 process='+pkg+' reason=4 (CRASH)'}.get(cmd,'')
            return Mock(returncode=0,stdout=out)
        run.side_effect=adb
        report=v.android_report('adb','addr','trialRoyale')
        self.assertIn('进程状态未知',report)
        self.assertNotIn('未找到主进程',report)
        self.assertIn('退出原因 · CRASH',report)

    def test_late_error_does_not_cancel_retry(self):
        u=v.USBStatus({'CameraID':'17EF:482F'})
        for now in (0,6):u.poll(now,lambda *args:True)
        u.receive({'id':'usb-CameraID1','error':{'class':'GenericError'}},7)
        self.assertIn('重试中',u.summary(8))
        u.receive({'id':'usb-CameraID1-retry','return':True},9)
        self.assertIn('已挂接',u.summary(10))

    def test_graphics_props_minimal(self):
        data='[ro.hardware.egl]: [mesa]\n[ro.serialno]: [secret]\n[ro.gfx.angle.supported]: [false]'
        rows=' '.join(v.graphics_props(data))
        self.assertNotIn('secret',rows)
        self.assertIn('EGL · mesa',rows)
        self.assertIn('Vulkan HAL · 未报告',rows)

class VulkanProbe(unittest.TestCase):
    def test_devices(self):
        output='{"devices":[{"properties":{"deviceName":"SwiftShader Device (private)"}},{"properties":{"deviceName":"private","deviceType":4}}]}'
        result=v.vulkan_status(0,output)
        self.assertIn('SwiftShader',result)
        self.assertIn('CPU',result)
        self.assertNotIn('private',result)
        self.assertIn('其他设备',v.vulkan_status(0,'[{"deviceName":"test"}]'))

    def test_uncertain(self):
        self.assertIn('未发现设备',v.vulkan_status(0,'{"devices":[]}'))
        self.assertIn('命令失败',v.vulkan_status(-1,''))
        self.assertIn('无法解析',v.vulkan_status(0,'permission denied'))
        self.assertIn('格式未知',v.vulkan_status(0,'{}'))
        self.assertIn('未识别',v.vulkan_status(0,'[{}]'))
