"""Run in isolated Python, embedded in the launcher."""
import hashlib
from vmops import disk_op, launch_vm, migration, UnconfirmedShutdown, AcceleratorError, check_accelerator_error
from vault import vault_action
import http.client
import errno
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

REPO = 'ArtemPozharov/gbos-win-whpx'
PIN = '28a4878357c62684fe716f3c8a00c7fdc4025ac9'
ARCHIVE = '50842f716b9ba1db33f839703d3b4c05f9f4bcf951254f6975c5beff215540ba'
RECOVERY = 'https://dl.google.com/device/recovery/ruby-user/16452207/recovery.zip'
DIGEST = '3c4dc7f636f29a1207e71d001fd2864aa20ce8354faecd2ef1ae47582b977f6c'
CORE = ('install.ps1', 'launcher/launch_googlebook.py', 'scripts/prepare_image.py')
DISKS = ('base.qcow2', 'vm.json', 'kernel', 'initrd.gz', 'cmdline.txt')


task_file = None
phase = ''
route_note = ''


def begin(step, text):
    global phase, route_note
    phase, route_note = step, ''
    report(text)


def local_fault(err):
    if getattr(err, 'errno', None) == errno.ENOSPC or getattr(err, 'winerror', None) == 112:
        return 'space'
    if isinstance(err, PermissionError):
        return 'access'
    return ''


class DownloadError(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__('校验失败，请检查镜像来源' if code == 'checksum' else '下载失败，请检查线路后重试')


def failure_code(err):
    if isinstance(err, AcceleratorError):
        return 'whpx'
    if isinstance(err, DiskUnavailable):
        return "diskbusy"
    if isinstance(err, UnconfirmedShutdown):
        return 'unclean'
    return local_fault(err) or (err.code if isinstance(err, DownloadError) else phase or 'unknown')



def report(stage, source='', done=0, total=0, speed=0, active=False, paused=False, **extra):
    if not task_file:
        return
    state = dict(Phase=phase, RouteNote=route_note, Stage=stage, Source=source, Done=done, Total=total,
                 Speed=round(speed, 4), Active=active, Paused=paused, **extra)
    tmp = Path(task_file + '.tmp')
    try:
        tmp.write_text(json.dumps(state), encoding='utf-8')
        tmp.replace(task_file + '.json')
    except PermissionError:
        pass


def checkpoint(source, done, total, speed=0):
    if not task_file:
        return
    control = Path(task_file + '.control')
    paused = False
    while True:
        try:
            action = control.read_text().strip()
        except OSError:
            action = ''
        if action == 'cancel':
            print('用户取消下载')
            raise SystemExit(20)
        if action != 'pause':
            break
        if not paused:
            report('下载已暂停', source, done, total, 0, True, True)
            paused = True
        time.sleep(.25)
    report('正在下载', source, done, total, speed, True)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(4194304), b''):
            h.update(chunk)
    return h.hexdigest()


def download(target, sources, expected):
    global route_note
    if phase != 'image' and expected != QEMU_HASH:
        route_note = ''
    if target.exists() and (not expected or digest(target) == expected):
        print('复用缓存', target.name)
        return
    part = target.with_suffix('.part')
    failure = 'network'
    for label, url in sources:
        for attempt in range(2):
            offset = part.stat().st_size if part.exists() and not attempt else 0
            checkpoint(label, offset, 0)
            print(label, '起点 MiB', offset >> 20)
            # Never truncate an earlier prefix when a server ignores Range.
            scratch = None
            try:
                req = urllib.request.Request(url, headers={'Range': f'bytes={offset}-'} if offset else {})
                with urllib.request.urlopen(req, timeout=25) as resp:
                    if not resp.geturl().startswith('https://'):
                        raise ValueError('禁止非 HTTPS 下载')
                    length = int(resp.headers.get('Content-Length',0))
                    if resp.status == 200:
                        offset = 0
                        total = length
                    else:
                        match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',resp.headers.get('Content-Range',''))
                        if resp.status != 206 or not match:
                            raise ValueError('无效的续传响应')
                        start, end, total = map(int,match.groups())
                        if start != offset or end < start or end >= total or (length and length != end-start+1):
                            raise ValueError('续传位置不匹配')
                    output = part
                    if not offset and part.exists() and part.stat().st_size:
                        with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as tmp:
                            scratch = Path(tmp.name)
                        output = scratch
                        route_note = '当前线路从头下载，原有分片暂时保留。'
                    started = time.monotonic()
                    last = 0
                    with output.open('ab' if offset else 'wb') as out:
                        while data := resp.read(65536 if expected == QEMU_HASH else 1048576):
                            out.write(data)
                            now = time.monotonic()
                            if now-last >= 1:
                                size = out.tell()
                                checkpoint(label, size, total, (size-offset)/1048576/max(.01,now-started))
                                print(f'{size >> 20} / {total >> 20 or "?"} MiB')
                                last = now
                        if total and out.tell() != total:
                            raise OSError('下载中断')
                checkpoint(label, output.stat().st_size, total)
                report('正在校验下载文件',label)
                if expected and digest(output) != expected:
                    output.unlink()
                    raise DownloadError('checksum')
                output.replace(target)
                if scratch:
                    part.unlink(missing_ok=True)
                route_note = ''
                return
            except (OSError, ValueError, EOFError, http.client.HTTPException, DownloadError) as err:
                if local_fault(err):
                    raise
                print(label, err)
                rejected = getattr(err, 'code', None) == 416
                if rejected and offset and expected and digest(part) == expected:
                    part.replace(target)
                    route_note = ''
                    return
                failure = 'checksum' if isinstance(err,DownloadError) else 'network'
                reason = '校验失败' if failure=='checksum' else '无法续传' if rejected else '传输失败'
                route_note = f'{label} {reason}，正在尝试其他下载方式。'
                if not offset or attempt or not (rejected or isinstance(err,(DownloadError,ValueError))):
                    break
            finally:
                if scratch:
                    scratch.unlink(missing_ok=True)
    raise DownloadError(failure)


COMPONENTS = ('assets','launcher','patches','scripts','install.ps1','Start-Googlebook.bat',
              'Start-Googlebook.ps1','LICENSE','.version')
PENDING = '.gbos-pending'


def recover_components(root):
    pending = root / PENDING
    if not pending.exists():
        return
    begin('scripts', '正在恢复中断前的运行组件')
    original = json.loads((pending/'original.json').read_text())
    if not isinstance(original, list) or any(n not in COMPONENTS for n in original):
        raise ValueError('组件恢复记录无效，已停止')
    # A restored entry no longer exists in pending. Recovery can itself be interrupted.
    for name in COMPONENTS:
        saved, dst = pending/name, root/name
        if name in original and not saved.exists():
            if not dst.exists():
                raise RuntimeError('找不到原组件：'+name)
            continue
        if dst.exists():
            dst.rename(pending/'discard'/name)
        if saved.exists():
            saved.rename(dst)
    pending.rename(root.parent/('interrupted-'+str(time.time_ns())))


def swap_components(root, src, version):
    pending = root/PENDING
    original = [name for name in COMPONENTS if (root/name).exists()]
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        journal = Path(tmp)/'journal'
        (journal/'discard').mkdir(parents=True)
        with (journal/'original.json').open('w') as f:
            json.dump(original, f)
            f.flush()
            os.fsync(f.fileno())
        journal.rename(pending)
    try:
        for name in COMPONENTS:
            dst = root/name
            if name in original:
                dst.rename(pending/name)
            if name == '.version':
                stamp = pending/'next'
                stamp.write_text(version)
                stamp.replace(dst)
            elif (src/name).exists():
                (src/name).rename(dst)
        pending.rename(root.parent/('backup-'+str(time.time_ns())))
    except Exception:
        recover_components(root)
        raise


def install_code(root, update, china, direct=False):
    marker = root / '.version'
    current = marker.read_text().strip() if marker.exists() else ''
    intact = all((root / name).is_file() for name in CORE)
    if current and intact and not update:
        return
    version = current or PIN
    if update:
        print('检查 GitHub 上游版本…')
        with urllib.request.urlopen(f'https://api.github.com/repos/{REPO}/commits/HEAD', timeout=20) as r:
            version = json.load(r)['sha']
        if version == current and intact:
            print('运行组件已是最新', version[:10])
            return
    if not re.fullmatch('[0-9a-f]{40}', version):
        raise ValueError('版本错误')
    print('安装运行组件', version[:10])
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp)
        archive = stage / 'runtime.zip'
        sources = [('GitHub', f'https://codeload.github.com/{REPO}/zip/{version}')]
        if china and version == PIN:
            sources.insert(int(direct), ('中国区 GitHub 加速', f'https://gh-proxy.org/https://github.com/{REPO}/archive/{version}.zip'))
        download(archive, sources, ARCHIVE if version == PIN else None)
        with zipfile.ZipFile(archive) as z:
            z.extractall(stage)
        src = stage / ('gbos-win-whpx-' + version)
        if not all((src / name).is_file() for name in CORE):
            raise ValueError('不兼容的上游目录结构')
        swap_components(root, src, version)


def accelerated(target):
    """Four bounded requests at a time, committing only contiguous chunks."""
    from concurrent.futures import ThreadPoolExecutor
    part = target.with_suffix('.part')
    step = 4 * 1024 * 1024
    if target.exists() and digest(target) == DIGEST:
        return
    start = part.stat().st_size if part.exists() else 0

    def fetch(a, b):
        req = urllib.request.Request(RECOVERY, headers={'Range': f'bytes={a}-{b}'})
        with urllib.request.urlopen(req, timeout=20) as r:
            prefix = f'bytes {a}-{b}/'
            cr = r.headers.get('Content-Range', '')
            if r.status != 206 or not cr.startswith(prefix) or not r.geturl().startswith('https://'):
                raise ValueError('服务器不支持分段')
            data = r.read(b-a+2)
            if len(data) != b-a+1:
                raise OSError('分段不完整')
            return data, int(cr[len(prefix):])

    source = 'Google 官方 · 4 路下载'
    checkpoint(source, start, 0)
    print(source)
    _, size = fetch(0, 0)
    if size > 16 * 1024**3 or start > size:
        raise ValueError('长度异常')
    begin = last = time.monotonic()
    with ThreadPoolExecutor(4) as pool, part.open('ab') as out:
        for pos in range(start, size, step*4):
            checkpoint(source, out.tell(), size, (out.tell()-start)/1048576/max(.01,time.monotonic()-begin))
            jobs = [pool.submit(fetch, i, min(i+step,size)-1)
                    for i in range(pos, min(pos+4*step,size), step)]
            for job in jobs:
                data, total = job.result()
                if total != size:
                    raise ValueError('镜像已变化')
                out.write(data)
                now = time.monotonic()
                if now-last >= 1:
                    print(f'{(out.tell()*1000//size)/10:.1f}% · {out.tell() >> 20} / {size >> 20} MiB · {(out.tell()-start)/1048576/(now-begin):.1f} MiB/s')
                    last = now
    checkpoint(source, size, size)
    report('正在校验恢复镜像')
    print('校验 SHA-256…')
    if digest(part) != DIGEST:
        part.unlink()
        raise ValueError('校验失败')
    part.replace(target)


def recovery(path, cfg):
    global route_note
    direct = bool(cfg.get('DirectRecovery'))
    if cfg['China'] and (direct or not cfg['Mirror']):
        try:
            return accelerated(path)
        except Exception as err:
            if local_fault(err):
                raise
            route_note = 'Google 四路下载未完成，已切换普通下载。'
            print('切换普通下载', err)
    sources = [('Google', RECOVERY)]
    if cfg['China'] and cfg['Mirror']:
        sources.insert(int(direct), ('自定义恢复镜像', cfg['Mirror']))
    download(path, sources, DIGEST)


def find_qemu(root):
    found = shutil.which('qemu-system-x86_64.exe')
    dirs = [root / 'qemu', root.parent / 'gbos-win-vm/qemu',
            Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'qemu']
    if found:
        dirs.append(Path(found).parent)
    for folder in dirs:
        if all((folder / name).is_file() for name in ('qemu-system-x86_64.exe', 'qemu-img.exe')):
            return folder
    return None


SEVEN = 'https://github.com/ip7z/7zip/releases/download/26.06/'
QEMU_URL = 'https://qemu.weilnetz.de/w64/2026/qemu-w64-setup-20260811.exe'
QEMU_HASH = 'f98a8aeb5f7faea9765b6dee28316c266cd179d80354a2fed8e50176f9a2e59f'
TOOLS = {
    '7zr.exe': 'e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc',
    '7z2606-x64.exe': '9b697f65ecc2d9b0152f5ee96d72dde522a7827690349d9307935dacf40f42ec',
}


QEMU_SIZE = 206615928
QEMU_CHUNK = 2 * 1024 * 1024


def parallel_qemu(target):
    """Keep four bounded reads in flight. Only a contiguous prefix hits disk."""
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor, wait
    from threading import Event, Lock
    part = target.with_suffix('.part')
    start = part.stat().st_size if part.exists() else 0
    if start > QEMU_SIZE:
        raise ValueError('QEMU 缓存大小异常')
    stop = Event()
    source = 'QEMU 11.1.0 · 官方四路'
    checkpoint(source, start, QEMU_SIZE)
    print(source, '续传起点', start, '字节')

    # Count unique bytes received, including ranges waiting for their turn
    # to be written. Retries never count a prefix twice.
    received = {}
    lock = Lock()

    def fetch(offset):
        end = min(offset+QEMU_CHUNK, QEMU_SIZE)-1
        req = urllib.request.Request(QEMU_URL, headers={
            'Range': f'bytes={offset}-{end}', 'Accept-Encoding': 'identity'})
        for attempt in range(2):
            if stop.is_set():
                return
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    if (r.status != 206 or not r.geturl().startswith('https://') or
                            r.headers.get('Content-Range') != f'bytes {offset}-{end}/{QEMU_SIZE}'):
                        raise ValueError('QEMU 分段响应无效')
                    buf = bytearray()
                    while len(buf) < end-offset+1:
                        if stop.is_set():
                            return
                        data = r.read(min(65536, end-offset+1-len(buf)))
                        if not data:
                            raise EOFError('分段接收不完整')
                        buf.extend(data)
                        with lock:
                            received[offset] = max(len(buf), received.get(offset, 0))
                    return buf
            except (OSError, EOFError, http.client.HTTPException):
                if attempt:
                    raise

    pool = ThreadPoolExecutor(4)
    pending = deque()
    offsets = iter(range(start, QEMU_SIZE, QEMU_CHUNK))

    def enqueue():
        offset = next(offsets, None)
        if offset is not None:
            pending.append(pool.submit(fetch, offset))

    try:
        with part.open('ab') as out:
            for _ in range(4):
                enqueue()
            begin = last = time.monotonic()
            while pending:
                job = pending[0]
                wait([job], timeout=.5)
                if job.done():
                    out.write(job.result())
                    out.flush()
                    pending.popleft()
                now = time.monotonic()
                with lock:
                    done = start + sum(received.values())
                speed = (done-start)/1048576/max(.01,now-begin)
                if (now-last >= 4 and done > start) or not pending:
                    print(f'{done >> 20} / {QEMU_SIZE >> 20} MiB · {speed:.2f} MiB/s')
                    last = now
                before = time.monotonic()
                checkpoint(source, done, QEMU_SIZE, speed)
                begin += time.monotonic()-before
                if len(pending) < 4:
                    enqueue()
    finally:
        stop.set()
        pool.shutdown(wait=True, cancel_futures=True)
    report('正在校验 QEMU 安装包', source)
    if part.stat().st_size != QEMU_SIZE or digest(part) != QEMU_HASH:
        part.unlink()
        raise DownloadError('checksum')
    part.replace(target)


def download_qemu(target, china):
    global route_note
    route_note = ''
    part = target.with_suffix('.part')
    if target.exists() and digest(target) == QEMU_HASH:
        print('复用已校验的 QEMU 安装包')
        return
    if china or (part.exists() and part.stat().st_size == QEMU_SIZE):
        try:
            return parallel_qemu(target)
        except (OSError, EOFError, ValueError, http.client.HTTPException, DownloadError) as err:
            if local_fault(err):
                raise
            print('QEMU 分段下载失败，回退单路', err)
            route_note = 'QEMU 分段请求未完成，已切换官方单路下载。'
    download(target, [('QEMU 11.1.0 · 官方单路', QEMU_URL)], QEMU_HASH)


def validate_bundle(folder):
    required = ('qemu-system-x86_64.exe', 'qemu-img.exe', 'SDL2.dll',
                'libglib-2.0-0.dll', 'share/bios-256k.bin', 'VERSION')
    if not all((folder / name).is_file() for name in required):
        raise ValueError('便携 QEMU 文件不完整')
    if (folder / 'VERSION').read_text().strip() != '11.1.0':
        raise ValueError('QEMU 版本不符')


def portable_qemu(root, china, direct=False):
    dest = root / 'qemu'
    if dest.exists() and any(dest.iterdir()):
        raise ValueError('保留已有 qemu 目录')
    cache = root / 'downloads'
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp)
        for name, checksum in TOOLS.items():
            url = SEVEN + name
            sources = [('7-Zip 官方', url)]
            if china:
                sources.insert(int(direct), ('7-Zip 加速', 'https://gh-proxy.org/' + url))
            download(stage / name, sources, checksum)
        installer = cache / 'qemu-20260811.exe'
        download_qemu(installer, china)
        report('正在提取便携 QEMU 11.1.0')
        bundle = stage / 'runtime'
        subprocess.run([stage/'7zr.exe', 'x', stage/'7z2606-x64.exe', '7z.exe', '7z.dll',
                        '-y', '-o'+str(stage/'tools')], cwd=stage, check=True, timeout=90)
        subprocess.run([stage/'tools/7z.exe', 'x', installer, '-y', '-o'+str(bundle),
                        '-bso0', '-bsp0'], cwd=stage, check=True, timeout=600)
        validate_bundle(bundle)
        for item in bundle.glob('qemu-system-*.exe'):
            if item.name not in ('qemu-system-x86_64.exe', 'qemu-system-x86_64w.exe'):
                item.unlink()
        for name in ('qemu-system-x86_64.exe', 'qemu-img.exe'):
            subprocess.run([bundle/name, '--version'], cwd=bundle, check=True, timeout=15)
        if dest.exists():
            dest.rmdir()
        bundle.rename(dest)
        print('便携 QEMU 11.1.0 已就绪')
        return dest


def ensure_qemu(root, china=False, direct=False):
    report('检查 QEMU 和磁盘工具')
    folder = find_qemu(root)
    if folder is None:
        try:
            folder = portable_qemu(root, china, direct)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as err:
            if local_fault(err):
                raise
            print('便携部署失败，改用 winget：', err)
    if folder is None:
        winget = shutil.which('winget.exe')
        if not winget:
            raise RuntimeError('缺少 QEMU 和 winget。请安装 Windows 应用安装程序或手动安装 QEMU 后重试。')
        report('正在通过 winget 安装 QEMU，请留意 Windows 确认窗口')
        print('安装 SoftwareFreedomConservancy.QEMU')
        code = subprocess.run([winget, 'install', '--exact', '--id', 'SoftwareFreedomConservancy.QEMU',
                               '--source', 'winget', '--accept-source-agreements',
                               '--accept-package-agreements']).returncode
        folder = find_qemu(root)
        if folder is None:
            raise RuntimeError(f'QEMU 安装后仍缺少必需文件（winget 返回码 {code}）。请检查安装目录或重启启动器。')
    os.environ['PATH'] = str(folder) + os.pathsep + os.environ.get('PATH', '')
    for name, step in [('qemu-system-x86_64.exe', 'emulator'), ('qemu-img.exe', 'image_tool')]:
        begin(step, '正在检查 ' + name)
        subprocess.run([folder / name, '--version'], check=True, timeout=15)


class DiskUnavailable(RuntimeError):
    pass


def guard_disk(root):
    disk = root/'prepared/userdata.qcow2'
    if not (root/'prepared/.unclean').exists() or not disk.exists():
        return
    folder = find_qemu(root)
    if not folder:
        return  # launch_vm still checks the disk after QEMU installation
    report('检查上次虚拟机的磁盘占用')
    try:
        subprocess.run([folder/'qemu-img.exe','info','--output=json',disk],
                       check=True, timeout=30, stdout=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as err:
        raise DiskUnavailable('无法读取用户盘，请确认上次虚拟机已退出') from err


def extract_raw(archive, raw):
    stage = raw.parent
    report('正在解压已校验的系统镜像')
    with zipfile.ZipFile(archive) as z:
        files = [f for f in z.infolist() if not f.is_dir() and f.filename.lower().endswith('.bin')]
        candidates = [f for f in files if 'android-desktop' in f.filename.lower()] or [
            f for f in files if 'recovery' in f.filename.lower()] or files
        if len(candidates) != 1 or not candidates[0].file_size:
            raise ValueError('恢复包中未找到唯一系统镜像')
        entry = candidates[0]
        if shutil.disk_usage(stage).free < entry.file_size + 2*1024**3:
            raise OSError(errno.ENOSPC, '解压系统镜像的可用空间不足')
        with z.open(entry) as src, raw.open('xb') as dst:
            shutil.copyfileobj(src, dst, 4 * 1024**2)


# Built from tests/avx.S. Only the temporary boot medium is attached.
AVX_BOOT = bytes.fromhex('fa0f0116687c0f20c06683e0fb6683c8030f22c0ea197c080066b810008ed88ed00f20e00d000604000f22e031c931d2b8070000000f01d1c5f857c0c5fc110500800000b810000000e7f4f48d7426000000000000000000ffff0000009acf00ffff00000092cf001700507c').ljust(510, b'\0') + b'\x55\xaa'
WHPX_CPU = 'max,waitpkg=off,la57=off,pks=off,pku=off,vmx=off,svm=off,pmu=off,arch-capabilities=off'


def guest_test(exe, medium, tcg, backend=None):
    cmd = [exe]
    if (exe.parent/'share').is_dir():
        cmd += ['-L', exe.parent/'share']
    cmd += ['-machine','q35','-accel','tcg' if tcg else 'whpx',
            '-cpu','max' if tcg else WHPX_CPU, '-m','128','-nic','none','-vga','none',
            '-no-reboot','-device','isa-debug-exit,iobase=0xf4,iosize=4',
            '-drive','file=avx.img,format=raw,if=virtio,snapshot=on']
    if backend:
        cmd += ['-display',backend+',gl=on','-device',
                'virtio-gpu-gl-pci,xres=960,yres=540,edid=off,romfile=,addr=02.0']
    else:
        cmd += ['-display','none']
    result = subprocess.run(cmd, cwd=medium, capture_output=True, timeout=25)
    if result.returncode != 33:
        check_accelerator_error(result.stderr[-4096:])
        raise RuntimeError(f'测试客体没有返回预期标记，退出码 {result.returncode}')


def graphics_test(exe, tcg):
    with tempfile.TemporaryDirectory() as tmp:
        boot = Path(tmp)/'avx.img'
        with boot.open('wb') as f:
            f.write(AVX_BOOT)
            f.truncate(4*1024**2)
        begin('avx_test','正在测试客体 AVX 指令')
        guest_test(exe, tmp, tcg)
        print('客体 AVX 与 YMM 指令通过', 'TCG' if tcg else 'WHPX')
        begin('gpu_device','正在检查 VirGL 设备')
        backend = gpu_backend(exe)
        begin('gl_test','正在创建 OpenGL 窗口并运行测试客体')
        guest_test(exe, tmp, tcg, backend)
        print('VirGL 设备与 OpenGL 窗口初始化通过',backend)


def gpu_backend(exe):
    devices = subprocess.run([exe, '-device', 'help'], capture_output=True, timeout=20, check=True)
    if b'virtio-gpu-gl-pci' not in devices.stdout + devices.stderr:
        raise RuntimeError('当前 QEMU 缺少 virtio-gpu-gl-pci，未回退到软件渲染')
    displays = subprocess.run([exe, '-display', 'help'], capture_output=True, timeout=20, check=True)
    for name in ('sdl', 'gtk'):
        if name.encode() in (displays.stdout + displays.stderr).split():
            return name
    raise RuntimeError('QEMU 缺少 SDL 或 GTK 显示后端')


def linux_builder():
    wsl = Path(os.environ['SystemRoot'])/'System32/wsl.exe'
    data = subprocess.run([wsl, '-l', '-q'], capture_output=True, timeout=30, check=True).stdout
    names = data.decode('utf-16' if b'\0' in data else 'utf-8-sig', errors='replace')
    for name in names.splitlines():
        name = name.strip()
        if re.fullmatch(r'(?:Ubuntu|Debian)(?:-[0-9.]+)?', name, re.I):
            return [str(wsl), '-d', name, '-u', 'root']
    raise RuntimeError('需要已初始化的 WSL Ubuntu 或 Debian')


def vendor_script(recipe):
    # Only reuse the pinned vendor edits. Keep Linux work in a private temporary
    # directory and never interpolate drive paths in the shell script.
    start = recipe.index('cp -a vend vend-virgl')
    end = recipe.index('rm -f /root/vendor-virgl.erofs', start)
    edits = recipe[start:end]
    if 'tar -xzf mesa-virgl.tar.gz -C vend-virgl/lib64' not in edits:
        raise ValueError('不兼容的 Mesa 构建脚本')
    return """set -eu
src=$PWD
work=$(mktemp -d /tmp/gbos-XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
if ! command -v mkfs.erofs >/dev/null || ! command -v fsck.erofs >/dev/null; then
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y erofs-utils
fi
cp "$src/mesa-virgl.tar.gz" .
mkdir vend
fsck.erofs --extract=vend "$src/vendor-stock.erofs"
cat "$src/plat_fc" vend/etc/selinux/vendor_file_contexts > contexts
""" + edits + """
mkfs.erofs -zlz4hc,12 -C65536 -T1230768000 --mount-point=/vendor --file-contexts=contexts gpu.erofs vend-virgl
cp gpu.erofs "$src/vendor-virgl.erofs"
"""


def prepare_gpu(root, tool, cfg):
    import zlib
    folder = root/'prepared'
    base = folder/'base.qcow2'
    dest = folder/'base-virgl.qcow2'
    if dest.is_file():
        return
    if (folder/'userdata-virgl.qcow2').exists() or not base.is_file():
        raise ValueError('缺少原基础盘，禁止重建已有用户盘的依赖')
    if (root/'.version').read_text().strip() != PIN:
        raise ValueError('自动构建仅支持已适配的上游版本 '+PIN[:10])
    begin('wsl', '正在检查 Ubuntu / Debian 构建环境')
    linux = linux_builder()
    print('WSL 发行版', linux[2])
    archive = root/'downloads/ruby-recovery.zip'
    begin('image','正在校验 VirGL 所需的恢复包')
    archive.parent.mkdir(exist_ok=True)
    recovery(archive, cfg)
    begin('gpu_build', '正在准备独立的 VirGL 图形镜像')
    with tempfile.TemporaryDirectory(dir=root, prefix='.gpu-') as tmp:
        stage = Path(tmp)
        raw = stage/'ruby-recovery.raw'
        extract_raw(archive, raw)
        assets = root/'assets'
        shutil.copyfile(assets/'mesa-virgl.tar.gz', stage/'mesa-virgl.tar.gz')
        (stage/'plat_fc').write_bytes(zlib.decompress((assets/'plat_file_contexts.zlib').read_bytes()))
        sys.path.insert(0, str(root/'scripts'))
        try:
            import build_vendor_virgl as builder
        finally:
            sys.path.pop(0)
        builder.pi.BUILD = stage
        builder.win_to_wsl = lambda path: path.name
        def build(_, recipe):
            report('正在使用 WSL 构建 Mesa 图形组件')
            script = vendor_script(recipe).encode()
            if hashlib.sha256(script).hexdigest() != 'a01b51e05599201cc750fb1e7889643aa597883dabdab54144c3e532f22fdd41':
                raise ValueError('WSL 构建步骤与受支持版本不一致')
            subprocess.run([*linux,'--cd',str(stage),'-e','bash','-s'],
                           input=script,check=True,timeout=3600)
        builder.wsl = build
        erofs = stage/'vendor-virgl.erofs'
        builder.build_erofs(erofs, raw, linux[2], stage/'mesa-virgl.tar.gz', None,
                            'vend', 'vend-virgl', '')
        report('正在生成和检查 VirGL 差分盘')
        overlay = stage/dest.name
        builder.pi.write_virgl_overlay(raw, erofs, base, overlay)
        # Check in the destination directory so the relative backing path resolves.
        scratch = folder/(stage.name+'.qcow2')
        overlay.rename(scratch)
        try:
            disk_op(tool,'check','-f','qcow2',scratch)
            info = json.loads(disk_op(tool,'info','--output=json',scratch))
            if info.get('backing-filename') != base.name or dest.exists():
                raise ValueError('差分盘依赖不符或已有同名磁盘')
            scratch.rename(dest)
        finally:
            scratch.unlink(missing_ok=True)


def assemble_disk(root, archive, tool):
    """Prepare a self-contained base from the verified ZIP, without install.ps1."""
    dest = root/'prepared'
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError('已有不完整的 prepared 目录，请先备份并检查，未覆盖任何文件')
    with tempfile.TemporaryDirectory(dir=root, prefix='.assemble-') as tmp:
        stage = Path(tmp)
        for name in ('assets', 'patches', 'launcher', 'scripts'):
            shutil.copytree(root/name, stage/name)
        raw = stage/'downloads/ruby-recovery.raw'
        raw.parent.mkdir()
        extract_raw(archive, raw)
        folder = stage/'prepared'
        folder.mkdir()
        def run_python(script, *args):
            subprocess.run([sys.executable, '-I', '-X', 'utf8', '-u', stage/script, *args],
                           cwd=stage, check=True)
        report('正在组装内核和基础盘')
        run_python('scripts/prepare_image.py')
        report('正在应用显示补丁')
        run_python('patches/color_fix/patch_color_format.py', folder/'initrd.gz', folder/'vm.json')
        if not all((folder/name).is_file() and (folder/name).stat().st_size for name in DISKS):
            raise ValueError('组装产物不完整')
        base = folder/'base.qcow2'
        def image(*args):
            return subprocess.run([tool, *args], cwd=folder, check=True, timeout=7200,
                                  stdout=subprocess.PIPE).stdout
        info = json.loads(image('info', '-f', 'qcow2', '--output=json', base))
        backing = info.get('backing-filename')
        if backing:
            if (folder/backing).resolve() != raw.resolve() or info.get('backing-filename-format') != 'raw':
                raise ValueError('基础盘引用了非预期的镜像')
            report('正在生成独立基础盘，请保留下载缓存')
            flat = folder/'standalone.qcow2'
            image('convert', '-f', 'qcow2', '-O', 'qcow2', base, flat)
            report('正在比对转换前后的虚拟磁盘')
            image('compare', '-f', 'qcow2', '-F', 'qcow2', base, flat)
            flat.replace(base)
        report('正在检查基础盘和启动文件')
        image('check', '-f', 'qcow2', base)
        manifest = json.loads((folder/'vm.json').read_text(encoding='utf-8'))['assets']
        for key, name in [('kernel','kernel'), ('cmdline','cmdline.txt'), ('initrd','initrd.gz')]:
            if manifest[key]['file'] != name or digest(folder/name) != manifest[key]['sha256']:
                raise ValueError('启动文件校验失败：'+name)
        if manifest['disk']['file'] != base.name:
            raise ValueError('基础盘名称不匹配')
        if dest.exists():
            dest.rmdir()  # Only an empty directory may be replaced.
        folder.rename(dest)
        print('独立基础盘准备完成，原恢复包已保留')


def run(root, action, cfg):
    guard_disk(root)
    recover_components(root)
    if action in ('recycle','purge','undelete','snapshot','verify','backup','restore','import-backup'):
        qemu = find_qemu(root)
        if not qemu:
            raise RuntimeError('请先准备 QEMU')
        return vault_action(root, action, cfg, qemu/'qemu-img.exe', report)
    if action == 'migrate':
        qemu = find_qemu(root)
        if not qemu:
            raise RuntimeError('请先启动一次虚拟机以准备 QEMU')
        migration(root, Path(cfg['Target']), qemu/'qemu-img.exe', report)
        return
    if action == 'gpucheck':
        begin('qemu','检查已安装的 QEMU')
        folder = find_qemu(root)
        if not folder:
            raise RuntimeError('请先安装 QEMU')
        return graphics_test(folder/'qemu-system-x86_64.exe', cfg.get('TCG',False))
    begin('scripts', '正在检查运行组件')
    install_code(root, action == 'update', cfg['China'], bool(cfg.get('DirectGit')))
    if action == 'update':
        return
    begin('qemu', '正在准备 QEMU')
    ensure_qemu(root, cfg['China'], bool(cfg.get('DirectGit')))
    if action == 'virgl':
        begin('gpu_device','正在检查 QEMU 的 VirGL 设备与显示后端')
        gpu_dir = find_qemu(root)
        backend = gpu_backend(gpu_dir/'qemu-system-x86_64.exe')
        if not (root/'prepared/base-virgl.qcow2').is_file() and not cfg.get('BuildGPU'):
            raise ValueError('请重新确认构建 VirGL 图形镜像')
        prepare_gpu(root, gpu_dir/'qemu-img.exe', cfg)
        if not all((root/'prepared'/name).is_file() for name in DISKS):
            raise ValueError('标准安装不完整')
    def ready():
        return all((root / 'prepared' / name).is_file() for name in DISKS)
    if not ready():
        cache = root / 'downloads'
        cache.mkdir(exist_ok=True)
        print('检查本地 Googlebook 恢复镜像 · 16452207，校验通过后直接复用')
        begin('image', '正在检查恢复镜像')
        recovery(cache / 'ruby-recovery.zip', cfg)
        print('恢复镜像 SHA-256 校验通过，正在准备虚拟磁盘…')
        begin('disk', '正在准备虚拟磁盘')
        assemble_disk(root, cache/'ruby-recovery.zip', find_qemu(root)/'qemu-img.exe')
        if not ready():
            raise RuntimeError('磁盘准备不完整，请检查安装日志')
    if action in ('launch','virgl'):
        print('启动 Googlebook，关闭虚拟机后可更新组件。')
        begin('boot', '已调用启动程序，请查看 QEMU 窗口')
        args = [sys.executable,'-u','launcher/launch_googlebook.py',
                '--qemu',str(find_qemu(root)/'qemu-system-x86_64.exe'),'--cpus',str(cfg['CPU']),
                '--memory-mb',str(cfg['RAM']*1024),'--resolution',cfg['Screen']]
        if cfg.get("NoAudio"):
            args.append("--no-audio")
        if cfg.get('TCG'):
            args.extend(['--accel','tcg','--cpu','max'])
            print('已选择 TCG 软件模拟，启动可能需要较长时间。')
        if action == 'virgl':
            args.extend(['--gpu','virgl','--display-backend',backend])
        if cfg['Full']:
            args.append('--fullscreen')
        launch_vm(root, args, find_qemu(root)/'qemu-img.exe', task_file, report)


if __name__ == '__main__':
    if sys.version_info < (3,11):
        raise RuntimeError('需要 Python 3.11+')
    task_file = sys.argv[3]
    root = Path.cwd()
    with (root / '.busy').open('a+b') as lock:
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            run(root, sys.argv[1], json.loads(sys.argv[2]))
        except Exception as err:
            code = failure_code(err)
            try:
                report('任务未完成', Failure=code)
            except OSError:
                # The progress file itself may be on the volume that filled up.
                if code == 'space':
                    raise SystemExit(21) from err
            if isinstance(err, UnconfirmedShutdown):
                raise SystemExit(str(err)) from None
            raise
