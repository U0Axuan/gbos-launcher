"""Run in isolated Python, embedded in the launcher."""
import hashlib
from vmops import monitor, xsave_cmdline, disk_op, launch_vm, migration, UnconfirmedShutdown, AcceleratorError, check_accelerator_error
from vault import vault_action
from gpu_builder import GPU_PACKAGES, gpu_build, GROW_PACKAGES, gpu_ramdisk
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
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def matches_download(path, expected):
    if len(expected) == 128:
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha512').hexdigest() == expected
    return digest(path) == expected


def download(target, sources, expected, quiet=False):
    global route_note
    if phase != 'image' and expected != QEMU_HASH:
        route_note = ''
    if target.exists() and (not expected or matches_download(target, expected)):
        print('复用缓存', target.name)
        return
    part = target.with_suffix('.part')
    failure = 'network'
    for label, url in sources:
        for attempt in range(2):
            offset = part.stat().st_size if part.exists() and not attempt else 0
            if not quiet: checkpoint(label, offset, 0)
            print(label, '起点 MiB', offset >> 20)
            # Never truncate an earlier prefix when a server ignores Range.
            scratch = None
            try:
                headers={'Range': f'bytes={offset}-'} if offset else {}
                if url.startswith('https://download.fydeos.io/'):
                    headers.update({'User-Agent':'GBOS-Launcher','Range':f'bytes={offset}-'})
                req=urllib.request.Request(url,headers=headers)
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
                                if not quiet: checkpoint(label, size, total, (size-offset)/1048576/max(.01,now-started))
                                print(f'{size >> 20} / {total >> 20 or "?"} MiB')
                                last = now
                        if total and out.tell() != total:
                            raise OSError('下载中断')
                if not quiet: checkpoint(label, output.stat().st_size, total)
                if not quiet: report('正在校验下载文件',label)
                if expected and not matches_download(output, expected):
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
                if rejected and offset and expected and matches_download(part, expected):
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


def github_routes(url):
    proxies=['gh-proxy.org','gh-proxy.com']
    selected=os.getenv('GBOS_GIT_ROUTE','')
    proxies.sort(key=lambda h: selected!='GitHub '+h)
    return [('GitHub '+h,'https://'+h+'/'+url) for h in proxies]


def install_code(root, update, china, direct=False, reset=False, before_swap=None):
    marker = root / '.version'
    current = marker.read_text().strip() if marker.exists() else ''
    intact = all((root / name).is_file() for name in CORE)
    if reset:
        current=''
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
            sources[int(direct):int(direct)]=github_routes(f'https://github.com/{REPO}/archive/{version}.zip')
        download(archive, sources, ARCHIVE if version == PIN else None)
        with zipfile.ZipFile(archive) as z:
            z.extractall(stage)
        src = stage / ('gbos-win-whpx-' + version)
        if not all((src / name).is_file() for name in CORE):
            raise ValueError('不兼容的上游目录结构')
        if before_swap:
            before_swap()
            begin("scripts", "正在替换已检查的运行组件")
        swap_components(root, src, version)


def accelerated(target, url=None):
    """Four bounded requests at a time, committing only contiguous chunks."""
    from concurrent.futures import ThreadPoolExecutor
    part = target.with_suffix('.part')
    step = 4 * 1024 * 1024
    if target.exists() and digest(target) == DIGEST:
        return
    start = part.stat().st_size if part.exists() else 0

    def fetch(a, b):
        req = urllib.request.Request(url or RECOVERY, headers={'Range': f'bytes={a}-{b}'})
        with urllib.request.urlopen(req, timeout=20) as r:
            prefix = f'bytes {a}-{b}/'
            cr = r.headers.get('Content-Range', '')
            if r.status != 206 or not cr.startswith(prefix) or not r.geturl().startswith('https://'):
                raise ValueError('服务器不支持分段')
            data = r.read(b-a+2)
            if len(data) != b-a+1:
                raise OSError('分段不完整')
            return data, int(cr[len(prefix):])

    source = 'Google 备用 · 4 路下载' if url else 'Google 官方 · 4 路下载'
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


def shared_archive(cfg):
    source=cfg.get('RecoverySource')
    if not source:
        return None
    path=Path(source)
    if not path.is_absolute() or path.name!='ruby-recovery.zip' or path.is_symlink() or not path.is_file():
        return None
    stream=None
    try:
        report('正在校验其他实例的本机恢复包')
        stream=path.open('rb')
        if hashlib.file_digest(stream,'sha256').hexdigest()==DIGEST:
            stream.seek(0)
            return stream
    except OSError:
        pass
    if stream is not None:
        stream.close()
    print('其他实例的恢复包不可用，保留原文件并按本机策略下载')
    return None


def fastest_recovery(sources):
    """Race fixed public endpoints without holding up startup on a dead route."""
    import queue, threading
    results = queue.Queue()
    def probe(label, url):
        result = None
        try:
            req = urllib.request.Request(url, headers={'Range':'bytes=0-262143'})
            with urllib.request.urlopen(req, timeout=4) as r:
                if (r.status == 206 and r.geturl().startswith('https://') and
                        r.headers.get('Content-Range','').startswith('bytes 0-262143/')):
                    data = r.read(262144)
                    if len(data) == 262144 and data.startswith(bytes.fromhex('504b0304')):
                        result = label
        except (OSError, ValueError, http.client.HTTPException):
            pass
        finally:
            results.put(result)
    deadline = time.monotonic()+5
    for label, url in sources.items():
        threading.Thread(target=probe, args=(label,url), daemon=True).start()
    for _ in sources:
        try:
            winner = results.get(timeout=max(0,deadline-time.monotonic()))
        except queue.Empty:
            break
        if winner:
            return winner
    return None


def recovery(path, cfg):
    global route_note
    alternatives={'Google 恢复包 · CDN':RECOVERY.replace('dl.google.com','redirector.gvt1.com/edgedl'),
                  'Google 恢复包 · 备用':RECOVERY.replace('dl.google.com','dl-ssl.google.com')}
    selected=cfg.get('RecoveryRoute')
    if cfg['China'] and not cfg['Mirror'] and not selected and not path.exists():
        report('正在自动选择恢复包下载线路')
        selected=fastest_recovery({'Google 官方恢复包':RECOVERY,**alternatives})
        print('恢复包线路',selected or '自动测速未成功，尝试官方直连')
    preferred=alternatives.get(selected)
    direct = bool(cfg.get('DirectRecovery'))
    if cfg['China'] and (direct or not cfg['Mirror']):
        try:
            return accelerated(path,preferred) if preferred else accelerated(path)
        except Exception as err:
            if local_fault(err):
                raise
            route_note = 'Google 四路下载未完成，已切换普通下载。'
            print('切换普通下载', err)
    sources = [('Google', RECOVERY)]
    if cfg['China'] and cfg['Mirror']:
        sources.insert(int(direct), ('自定义恢复镜像', cfg['Mirror']))
    if cfg['China']:
        sources.extend(alternatives.items())
        if preferred:
            sources.sort(key=lambda item:item[1]!=preferred)
    download(path, sources, DIGEST)


QEMU_BUILD = '20261218'
QEMU_VERSION = '11.2.0'


def find_qemu(root):
    folder = root / ('qemu-' + QEMU_BUILD)
    if not folder.exists():
        return None
    validate_bundle(folder)
    if (folder / '.gbos-source').read_text().strip() != QEMU_HASH:
        raise ValueError('QEMU 来源标记不匹配')
    return folder


SEVEN = 'https://github.com/ip7z/7zip/releases/download/26.06/'
QEMU_URL = 'https://qemu.weilnetz.de/w64/2026/qemu-w64-setup-20261218.exe'
QEMU_HASH = 'ce9e978ccf715a9cb987c7097ce7e99eb60567af771672eb215895943e89e3e0fa86dafa21394cd4dcfcb9b3f796515c43daa3dd1bef8983917bcc0466a6d2c8'
TOOLS = {
    '7zr.exe': 'e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc',
    '7z2606-x64.exe': '9b697f65ecc2d9b0152f5ee96d72dde522a7827690349d9307935dacf40f42ec',
}


QEMU_SIZE = None  # Probe once per download when using ranges.
QEMU_CHUNK = 2 * 1024 * 1024


def parallel_qemu(target):
    """Keep four bounded reads in flight. Only a contiguous prefix hits disk."""
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor, wait
    from threading import Event, Lock
    part = target.with_suffix('.part')
    size = QEMU_SIZE
    if size is None:
        with urllib.request.urlopen(urllib.request.Request(QEMU_URL, method='HEAD'), timeout=15) as resp:
            size = int(resp.headers.get('Content-Length', 0))
            if not resp.geturl().startswith('https://') or not 0 < size < 1024**3:
                raise ValueError('无法确认安装包长度')
    start = part.stat().st_size if part.exists() else 0
    if start > size:
        raise ValueError('QEMU 缓存大小异常')
    stop = Event()
    source = f'QEMU {QEMU_VERSION} · 官方四路'
    checkpoint(source, start, size)
    print(source, '续传起点', start, '字节')

    # Count unique bytes received, including ranges waiting for their turn
    # to be written. Retries never count a prefix twice.
    received = {}
    lock = Lock()

    def fetch(offset):
        end = min(offset+QEMU_CHUNK, size)-1
        req = urllib.request.Request(QEMU_URL, headers={
            'Range': f'bytes={offset}-{end}', 'Accept-Encoding': 'identity'})
        for attempt in range(2):
            if stop.is_set():
                return
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    if (r.status != 206 or not r.geturl().startswith('https://') or
                            r.headers.get('Content-Range') != f'bytes {offset}-{end}/{size}'):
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
    offsets = iter(range(start, size, QEMU_CHUNK))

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
                    print(f'{done >> 20} / {size >> 20} MiB · {speed:.2f} MiB/s')
                    last = now
                before = time.monotonic()
                checkpoint(source, done, size, speed)
                begin += time.monotonic()-before
                if len(pending) < 4:
                    enqueue()
    finally:
        stop.set()
        pool.shutdown(wait=True, cancel_futures=True)
    report('正在校验 QEMU 安装包', source)
    if part.stat().st_size != size or not matches_download(part, QEMU_HASH):
        part.unlink()
        raise DownloadError('checksum')
    part.replace(target)


def download_qemu(target, china):
    global route_note
    route_note = ''
    part = target.with_suffix('.part')
    if target.exists() and matches_download(target, QEMU_HASH):
        print('复用已校验的 QEMU 安装包')
        return
    if china or (QEMU_SIZE and part.exists() and part.stat().st_size == QEMU_SIZE):
        try:
            return parallel_qemu(target)
        except (OSError, EOFError, ValueError, http.client.HTTPException, DownloadError) as err:
            if local_fault(err):
                raise
            print('QEMU 分段下载失败，回退单路', err)
            route_note = 'QEMU 分段请求未完成，已切换官方单路下载。'
    download(target, [(f'QEMU {QEMU_VERSION} · 官方单路', QEMU_URL)], QEMU_HASH)


def validate_bundle(folder):
    required = ('qemu-system-x86_64.exe', 'qemu-img.exe',
                'libglib-2.0-0.dll', 'share/bios-256k.bin', 'VERSION')
    if not all((folder / name).is_file() for name in required):
        raise ValueError('便携 QEMU 文件不完整')
    if (folder / "VERSION").read_text().strip() != QEMU_VERSION:
        raise ValueError(f"QEMU 版本与 {QEMU_BUILD} 构建不符，应为 {QEMU_VERSION}")


def portable_qemu(root, china, direct=False):
    dest = root / ('qemu-' + QEMU_BUILD)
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
                sources[int(direct):int(direct)]=github_routes(url)
            download(stage / name, sources, checksum)
        installer = cache / f'qemu-{QEMU_BUILD}.exe'
        download_qemu(installer, china)
        report('正在提取便携 QEMU')
        bundle = stage / 'runtime'
        subprocess.run([stage/'7zr.exe', 'x', stage/'7z2606-x64.exe', '7z.exe', '7z.dll',
                        '-y', '-o'+str(stage/'tools')], cwd=stage, check=True, timeout=90)
        subprocess.run([stage/'tools/7z.exe', 'x', installer, '-y', '-o'+str(bundle),
                        '-bso0', '-bsp0'], cwd=stage, check=True, timeout=600)
        validate_bundle(bundle)
        (bundle / '.gbos-source').write_text(QEMU_HASH)
        for item in bundle.glob('qemu-system-*.exe'):
            if item.name not in ('qemu-system-x86_64.exe', 'qemu-system-x86_64w.exe'):
                item.unlink()
        for name in ('qemu-system-x86_64.exe', 'qemu-img.exe'):
            subprocess.run([bundle/name, '--version'], cwd=bundle, check=True, timeout=15)
        if dest.exists():
            dest.rmdir()
        bundle.rename(dest)
        print('便携 QEMU 已就绪', dest)
        return dest


def ensure_qemu(root, china=False, direct=False):
    report('检查 QEMU 和磁盘工具')
    folder = find_qemu(root) or portable_qemu(root, china, direct)
    os.environ['PATH'] = str(folder) + os.pathsep + os.environ.get('PATH', '')
    for name, step in [('qemu-system-x86_64.exe', 'emulator'), ('qemu-img.exe', 'image_tool')]:
        begin(step, '正在检查 ' + name)
        subprocess.run([folder / name, '--version'], check=True, timeout=15)


class DiskUnavailable(RuntimeError):
    pass


def guard_disk(root):
    for suffix in ('','-virgl'):
        guard_layer(root, suffix)


def guard_layer(root, suffix):
    disk = root/'prepared'/('userdata'+suffix+'.qcow2')
    if not (root/'prepared'/('.unclean'+suffix)).exists() or not disk.exists():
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


# Rebuild with tests/build_linux_avx.py. Tiny static PID 1 and console nodes.
LINUX_PROBE = bytes.fromhex('1f8b0800000000000203333037303730348000306d62989a62801d181a90074c608c94d43206060603643b8dc084a1850185769aa2a94f46b2533f393faf383f2715dd6e532ad90d539704a52d91edcece2d4e47b3d7184458101bce86491624868141665e66090343bdab8f1b132323030c3031d8318078150c0e60be0354fc07030238305800d5383030035583d4b23230a0c822d3cfa03c18cd2000a13c9adf381cfd117ee0e81f4116951d4c20915e5b6f20b50f64a2e1257ed6cee33b18c1c2a64a406a971090e067ddb11248ed5f7befe1bf7d9992421abbeefc53747605a9e6e77677f20f8ef7f1f40b8d88770c8b88f7f7e6d24704ad5e7146714951496212835e496a450903c5801b8841ce6383f261e15501e5e7a1a967c4c267c6622e2c9c0409e847492b2644a63d52012cad1a8404397afab806292a2a82ec06005b10475210040000')


def kernel_test(exe, medium, kernel, cfg):
    serial = Path(medium)/'kernel.log'
    initrd = Path(medium)/'probe.gz'
    initrd.write_bytes(LINUX_PROBE)
    tcg = cfg.get('TCG', False)
    standard = not tcg and cfg.get('StandardXSAVE',False)
    append = 'console=ttyS0,115200 earlycon=uart8250,io,0x3f8,115200 ignore_loglevel rdinit=/init panic=1 loglevel=8'
    cmd = [exe]
    if (exe.parent/'share').is_dir():
        cmd += ['-L',exe.parent/'share']
    cmd += ['-machine','q35','-accel','tcg' if tcg else 'whpx',
            '-cpu','max' if tcg else WHPX_CPU, '-smp',f"sockets=1,cores={cfg['CPU']},threads=1",
            '-m','768','-nodefaults','-nic','none','-display','none','-no-reboot',
            '-kernel',kernel.resolve(),'-initrd',initrd,'-serial','file:kernel.log',
            '-append', xsave_cmdline(append) if standard else append]
    print('内核测试', 'TCG' if tcg else 'WHPX', cfg['CPU'], '核',
          '标准 XSAVE' if standard else '默认 CPU 特性')
    try:
        result = subprocess.run(cmd,cwd=medium,capture_output=True,timeout=60)
    finally:
        data = serial.read_bytes() if serial.exists() else b''
        for line in data.splitlines():
            if any(k in line for k in (b'XSAVE consistency',b'Enabled xstate',b'Clearing CPUID',
                                        b'invalid opcode',b'Kernel panic -',b'GBOS_LINUX_AVX_OK')):
                print(line.decode('utf-8','replace'))
    if result.returncode:
        check_accelerator_error(result.stderr[-4096:])
    if b'XSAVE consistency problem' in data:
        raise RuntimeError('内核检测到 XSAVE 状态区大小不一致，AVX 不可用')
    if result.returncode or b'GBOS_LINUX_AVX_OK' not in data or b'Kernel panic -' in data:
        raise RuntimeError('客体内核未确认用户态 AVX 与 YMM 指令成功，OpenGL 尚未测试')
    if standard and b"using 'standard' format" not in data:
        raise RuntimeError('无法确认内核已采用标准 XSAVE 格式')
    print('Android 内核用户态 AVX 与 YMM 测试通过')


def sleep_probe(exe, cfg, backend, detail=None):
    """Use only a disposable AVX boot disk. Never attach an installed VM."""
    detail = {} if detail is None else detail
    detail['stage']='临时盘转换'
    def failed(reason, raw=None):
        detail['reason']=reason
        print('休眠自测',detail['stage'],reason,raw or '')
        return False
    tcg=cfg.get('TCG',False)
    with tempfile.TemporaryDirectory() as tmp:
        stage=Path(tmp)
        tool=exe.with_name('qemu-img.exe')
        disk=stage/'probe.qcow2'
        with (stage/'boot.img').open('wb') as f:
            f.write(AVX_BOOT)
            f.truncate(4*1024**2)
        disk_op(tool,'convert','-f','raw','-O','qcow2',stage/'boot.img',disk)
        cmd=[exe]
        if (exe.parent/'share').is_dir():
            cmd+=['-L',exe.parent/'share']
        cmd+=['-machine','q35','-accel','tcg' if tcg else 'whpx',
              '-cpu','max' if tcg else WHPX_CPU,'-m','256','-nic','none','-vga','none',
              '-smp',str(cfg['CPU']),'-no-reboot','-device','isa-debug-exit,iobase=0xf4,iosize=4',
              '-drive','file=probe.qcow2,format=qcow2,if=virtio']
        if backend:
            cmd+=['-display',backend+',gl=on','-device',
                  'virtio-gpu-gl-pci,xres=960,yres=540,edid=off,romfile=,addr=02.0']
        else:
            cmd+=['-display','none']
        # Windows stdio needs a reply between commands. The timer only owns
        # this disposable probe, which never opens a real user's disk.
        detail['stage']='QMP 连接'
        import threading
        with (stage/'probe.log').open('wb') as log, subprocess.Popen(
                cmd+['-S','-qmp','stdio'],cwd=stage,stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=log,bufsize=0) as proc:
            def expire():
                detail['reason']='等待 QEMU 超时（45 秒）'
                proc.kill()
            timer=threading.Timer(45,expire)
            timer.start()
            try:
                hello=proc.stdout.readline()
                if not hello or 'QMP' not in json.loads(hello):
                    return failed(detail.get('reason','未收到 QMP 握手'))
                for name,arguments in [('qmp_capabilities',{}),('human-monitor-command',{'command-line':'savevm gbtest'}),('quit',{})]:
                    detail['stage']={'qmp_capabilities':'QMP 协商','human-monitor-command':'保存快照','quit':'退出测试进程'}[name]
                    data=(json.dumps(dict(execute=name,id=name,arguments=arguments))+'\n').encode()
                    if proc.stdin.write(data)!=len(data):
                        return failed('写入命令不完整')
                    for line in proc.stdout:
                        reply=json.loads(line)
                        if reply.get('id')==name:
                            if 'error' in reply or (name=='human-monitor-command' and reply.get('return')):
                                return failed(sleep_reason(str(reply),'QEMU 拒绝命令'),reply)
                            break
                    else:
                        return failed(detail.get('reason','QMP 响应中断'))
                proc.wait(timeout=10)
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
                if proc.returncode:
                    raw=(stage/'probe.log').read_bytes()[-1500:].decode('utf8','replace')
                    print('休眠自测进程退出',proc.returncode,raw)
                    if 'reason' not in detail or detail['reason'] in ('未收到 QMP 握手','QMP 响应中断'):
                        detail['reason']=sleep_reason(raw,detail.get('reason','进程退出码 '+str(proc.returncode)))
        detail['stage']='快照校验'
        info=json.loads(disk_op(tool,'info','-f','qcow2','--output=json',disk))
        if proc.returncode or not any(s.get('name')=='gbtest' and s.get('vm-state-size')
                                        for s in info.get('snapshots',[])):
            print('设备未确认保存',(stage/'probe.log').read_bytes()[-500:].decode('utf8','replace'))
            return failed(detail.get('reason','未找到含内存状态的快照'))
        detail['stage']='加载快照并执行 AVX'
        restored=subprocess.run(cmd+['-loadvm','gbtest'],cwd=stage,capture_output=True,timeout=45)
        if restored.returncode!=33:
            print('恢复后测试客体未完成 AVX 指令',restored.stderr[-500:].decode('utf8','replace'))
            return failed(sleep_reason(restored.stderr.decode('utf8','replace'),'恢复退出码 '+str(restored.returncode)+'，预期 33'))
        return True



def sleep_reason(raw, default):
    text=raw.lower()
    if 'display ' in text and 'is not available' in text:
        return '显示后端不可用'
    if 'whpx:' in text and 'no space left' in text:
        return 'WHPX 初始化失败'
    for needle,hint in [('not migratable','设备不支持迁移'),('non-migratable','设备不支持迁移'),
                        ('migration is disabled','设备禁用迁移'),('migration is blocked','迁移受阻'),
                        ('no space left','临时盘空间不足'),('permission denied','访问被拒绝'),
                        ('failed to load','加载失败'),('whpx:','WHPX 报错'),
                        ('display backend','显示后端不可用'),('could not initialize sdl','SDL 初始化失败'),
                        ('not a valid device','设备不可用'),('opengl','OpenGL 初始化异常')]:
        if needle in text:
            return ('VirGL · ' if 'virtio-gpu' in text or 'virgl' in text else '')+hint
    return default


def sleep_diagnosis(exe,cfg,backend):
    def attempt(display):
        detail={}
        try:
            ok=sleep_probe(exe,cfg,display,detail)
        except (OSError,ValueError,subprocess.SubprocessError) as err:
            print('休眠自测异常',detail,err)
            ok=False
            if isinstance(err,subprocess.TimeoutExpired):
                detail['reason']=f'超时（{err.timeout} 秒）'
            elif isinstance(err,json.JSONDecodeError):
                detail.setdefault('reason','QMP 或磁盘信息无法解析')
            else:
                detail.setdefault('reason',type(err).__name__)
        if ok:
            return ''
        return detail.get('stage','准备')+' · '+detail.get('reason','未完成')
    mode=('TCG' if cfg.get('TCG') else 'WHPX')+' / '+(backend or '无图形')
    why=attempt(backend)
    if not why:
        return mode+' · 临时客体已跨进程恢复并通过 AVX 测试'
    result=mode+' · 休眠失败于'+why
    if backend and detail_worth_retry(why):
        begin('gl_test','正在用相同加速器进行无图形休眠对照')
        baseline=attempt(None)
        result+='。无图形对照'+('失败于'+baseline if baseline else '通过，差异集中在图形配置')
    return result+'。请使用暂停或正常关机'


def detail_worth_retry(why):
    return not why.startswith('临时盘转换') and '空间不足' not in why and '访问被拒绝' not in why


def graphics_test(exe, kernel, cfg):
    tcg = cfg.get('TCG',False)
    with tempfile.TemporaryDirectory() as tmp:
        boot = Path(tmp)/'avx.img'
        with boot.open('wb') as f:
            f.write(AVX_BOOT)
            f.truncate(4*1024**2)
        begin('avx_test','正在测试客体 AVX 指令')
        kernel_test(exe, tmp, kernel, cfg)
        begin('gpu_device','正在检查 VirGL 设备')
        backend = gpu_backend(exe, cfg.get('Backend'))
        begin('gl_test','正在创建 OpenGL 窗口并运行测试客体')
        try:
            guest_test(exe,tmp,tcg,backend)
        except AcceleratorError:
            raise
        except (RuntimeError,subprocess.TimeoutExpired):
            if cfg.get('Backend') or backend!='sdl':
                raise
            print('SDL 初始化未通过，保持原加速器并尝试 GTK')
            backend=gpu_backend(exe,'gtk')
            guest_test(exe,tmp,tcg,backend)
        print('VirGL 设备与 OpenGL 窗口初始化通过',backend)
        return backend


def gpu_backend(exe, preferred=None):
    devices = subprocess.run([exe, '-device', 'help'], capture_output=True, timeout=20, check=True)
    if b'virtio-gpu-gl-pci' not in devices.stdout + devices.stderr:
        raise RuntimeError('当前 QEMU 缺少 virtio-gpu-gl-pci，未回退到软件渲染')
    displays = subprocess.run([exe, '-display', 'help'], capture_output=True, timeout=20, check=True)
    for name in ('sdl', 'gtk'):
        if preferred and preferred != name:
            continue
        if name.encode() in (displays.stdout + displays.stderr).split():
            return name
    raise RuntimeError('QEMU 缺少 SDL 或 GTK 显示后端')


def debian_mirrors(path):
    return [(name+' Debian 镜像','https://'+host+'/debian/'+path) for name,host in
            [('中科大','mirrors.ustc.edu.cn'),('清华','mirrors.tuna.tsinghua.edu.cn'),
             ('阿里云','mirrors.aliyun.com'),('华为云','mirrors.huaweicloud.com')]]


def prepare_gpu(root, tool, cfg, *, pastel=False):
    folder = root/'prepared'
    base = folder/'base.qcow2'
    dest = folder/'base-virgl.qcow2'
    if dest.is_file():
        return
    if (folder/'userdata-virgl.qcow2').exists() or not base.is_file():
        raise ValueError('缺少原基础盘，禁止重建已有用户盘的依赖')
    if (root/'.version').read_text().strip() != PIN:
        raise ValueError('自动构建仅支持已适配的上游版本 '+PIN[:10])
    assets = root/'assets'
    if not all((assets/name).is_file() for name in ('mesa-virgl.tar.gz','plat_file_contexts.zlib')):
        raise ValueError('缺少上游 Mesa 组件，请检查运行组件')
    cache = root/'downloads'/'gpu-tools'
    cache.mkdir(parents=True, exist_ok=True)
    packages = []
    for index, (name, (path, checksum)) in enumerate(GPU_PACKAGES.items(), 1):
        begin('gpu_tools', f'正在检查图形构建工具 {index}/{len(GPU_PACKAGES)}')
        sources = [('Debian', 'https://deb.debian.org/debian/'+path)]
        if cfg.get('China'):
            sources[:0]=debian_mirrors(path)
        sources.append(('Debian 历史归档','https://snapshot.debian.org/archive/debian/20261214T000000Z/'+path))
        target = cache/(checksum+'.deb')
        download(target, sources, checksum)
        packages.append(target)
    begin('gpu_build','正在读取已有基础盘的图形分区')
    gpu_build(folder, tool, assets, packages, report, bluetooth=bool(cfg.get('BluetoothID')), pastel=pastel)


DATA_PRESETS = (16, 32, 64, 128, 256)


def set_data_size(script, gib):
    # Only the throwaway assembly tree is edited. Keep the upstream default untouched.
    if type(gib) is not int or gib not in DATA_PRESETS:
        raise ValueError('不支持的数据分区容量')
    if gib == 16:
        return
    old = b'userdata_size = 16 * 1024 * 1024 * 1024'
    content = script.read_bytes()
    if content.count(old) != 1:
        raise ValueError('当前上游脚本的分区布局已变化，请使用默认容量')
    script.write_bytes(content.replace(old, old.replace(b'16', str(gib).encode())))


def check_data_layout(head, tail, sectors, gib):
    import struct
    import zlib
    def check_header(h, primary):
        if len(h)!=512 or h[:8]!=b'EFI PART' or struct.unpack_from('<I',h,12)[0]!=92:
            raise ValueError('GPT 表头无效')
        if zlib.crc32(h[:16]+bytes(4)+h[20:92])!=struct.unpack_from('<I',h,16)[0]:
            raise ValueError('GPT 表头校验失败')
        current, other, low, high = struct.unpack_from('<QQQQ',h,24)
        lba,count,size,crc = struct.unpack_from('<QIII',h,72)
        if size!=128 or not 1<=count<=128 or (current,other)!=((1,sectors-1) if primary else (sectors-1,1)):
            raise ValueError('GPT 主备位置无效')
        span=(count*size+511)//512
        if lba!=(2 if primary else sectors-1-span) or low<2+span or high!=sectors-2-span:
            raise ValueError('GPT 分区范围无效')
        return low,high,h[56:72],count,crc
    first=check_header(head[512:1024],True)
    if check_header(tail[-512:],False)!=first:
        raise ValueError('GPT 主备信息不一致')
    low,high,_,count,crc=first
    table=head[1024:1024+count*128]
    offset=len(tail)-512-((count*128+511)//512)*512
    if len(table)!=count*128 or table!=tail[offset:offset+len(table)] or zlib.crc32(table)!=crc:
        raise ValueError('GPT 主备分区表校验失败')
    data=[]
    for i in range(0,len(table),128):
        part=table[i:i+128]
        if part[:16]==bytes(16):
            continue
        start,end=struct.unpack_from('<QQ',part,32)
        if not low<=start<=end<=high:
            raise ValueError('分区越界')
        if part[56:].decode('utf-16le',errors='replace').rstrip(chr(0))=='userdata':
            data.append((start,end))
        elif end>high-gib*2097152:
            raise ValueError('数据分区重叠')
    if data!=[(high-gib*2097152+1,high)]:
        raise ValueError('Android 数据分区实际容量与选择不符')


def verify_data_image(image, stage, sectors, gib):
    if not gib*2097152 < sectors < 2048*2097152:
        raise ValueError('虚拟盘总容量异常')
    image('dd','-f','qcow2','if=base.qcow2','of=../head.gpt','bs=512','count=34')
    image('dd','-f','qcow2','if=base.qcow2','of=../tail.gpt','bs=512','skip='+str(sectors-33))
    check_data_layout((stage/'head.gpt').read_bytes(),(stage/'tail.gpt').read_bytes(),sectors,gib)


def assemble_disk(root, archive, tool, data_gib=16):
    """Prepare a self-contained base from the verified ZIP, without install.ps1."""
    dest = root/'prepared'
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError('已有不完整的 prepared 目录，请先备份并检查，未覆盖任何文件')
    with tempfile.TemporaryDirectory(dir=root, prefix='.assemble-') as tmp:
        stage = Path(tmp)
        for name in ('assets', 'patches', 'launcher', 'scripts'):
            shutil.copytree(root/name, stage/name)
        set_data_size(stage/'scripts/prepare_image.py',data_gib)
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
        report('核对 Android 数据分区与备份分区表')
        verify_data_image(image,stage,info['virtual-size']//512,data_gib)
        (folder/'userdata-gib').write_text(str(data_gib),encoding='ascii')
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


def battery_tools(root, live=False):
    # Use only a verified copy. Do not select arbitrary adb.exe from the VM directory.
    cache = root/'downloads'
    cache.mkdir(exist_ok=True)
    path = cache/'platform-tools_r37.0.1-win.zip'
    download(path,[('Android 平台工具','https://dl.google.com/android/repository/'+path.name)],
             '45f4d63113e895ebde0c90f194099a4676b6ac653bd28d54314a9e022bbc1a99',quiet=live)
    dest = root/'adb-37.0.1'
    dest.mkdir(exist_ok=True)
    with zipfile.ZipFile(path) as z:
        for name in ('AdbWinApi.dll','AdbWinUsbApi.dll','adb.exe'):
            data = z.read('platform-tools/'+name)
            target = dest/name
            if not target.exists() or target.read_bytes() != data:
                temp = target.with_suffix('.part')
                temp.write_bytes(data)
                temp.replace(target)
    return dest/'adb.exe'


FYDE_IMAGES = {
    'official:iris': ('iris','8875fc53ba4ab88cfb97daab4c088b9f7094ae6939cf46f659f710f9b2376e80'),
    'official:apu': ('apu','cceafcbe86f0fb95bec87c17feba0d3a1e174db7a82e6c2dd3a7f02706321e38'),
}


def fyde_image(root, source):
    if source not in FYDE_IMAGES:
        return source
    edition, expected = FYDE_IMAGES[source]
    cache = root/'fyde-images'
    cache.mkdir(exist_ok=True)
    raw = cache/f'FydeOS_for_PC_{edition}_v23.2-com.bin'
    archive = raw.with_suffix('.bin.zip')
    stamp = raw.with_suffix('.sha256')
    begin('image','检查 FydeOS 23.2 镜像')
    if raw.is_file() and stamp.is_file() and stamp.read_text().strip() == expected+':'+digest(raw):
        return str(raw)
    url = 'https://download.fydeos.io/v23.2/'+archive.name
    download(archive, [('FydeOS 官网 · 23.2 '+edition,url)],expected)
    report('解压 FydeOS 镜像',edition)
    work = raw.with_suffix('.tmp')
    try:
        with zipfile.ZipFile(archive) as z:
            entries = [x for x in z.infolist() if x.filename.lower().endswith(('.bin','.img'))]
            if len(entries)!=1 or not 1024 <= entries[0].file_size <= 32<<30:
                raise ValueError('官方压缩包中没有唯一有效镜像')
            entry = entries[0]
            if shutil.disk_usage(cache).free < entry.file_size+(512<<20):
                raise ValueError('解压空间不足，请释放磁盘空间后重试，已保留下载')
            h = hashlib.sha256()
            with z.open(entry) as src, work.open('wb') as out:
                while block := src.read(4<<20):
                    h.update(block)
                    out.write(block)
            with work.open('rb') as f:
                f.seek(512)
                if f.read(8)!=b'EFI PART':
                    raise ValueError('FydeOS 镜像 GPT 无效')
        work.replace(raw)
        stamp.write_text(expected+':'+h.hexdigest())
        archive.unlink(missing_ok=True)
        return str(raw)
    finally:
        work.unlink(missing_ok=True)


def fyde_disk(root, tool, mode, size):
    disk=root/'fyde-system.qcow2'
    if mode=='live':
        return None
    if mode not in ('install','disk') or disk.is_symlink():
        raise ValueError('FydeOS 启动方式或系统盘路径异常')
    if not disk.exists():
        if mode!='install' or size not in (32,64,128,256):
            raise ValueError('请先创建 FydeOS 系统盘')
        if shutil.disk_usage(root).free < 10*1024**3:
            raise OSError(28,'请先释放系统盘空间')
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            target=Path(tmp)/'new.qcow2'
            disk_op(tool,'create','-f','qcow2',target,str(size)+'G')
            disk_op(tool,'check','-f','qcow2',target)
            if disk.exists():
                raise ValueError('系统盘已存在')
            target.rename(disk)
    elif mode=='install':
        raise ValueError('系统盘已存在，请确认后再重新进入安装程序')
    info=json.loads(disk_op(tool,'info','-f','qcow2','--output=json',disk))
    if info.get('backing-filename') or info.get('data-file') or info.get('format-specific',{}).get('data',{}).get('data-file'):
        raise ValueError('系统盘有外部依赖，已停止')
    disk_op(tool,'check','-f','qcow2',disk)
    return disk


def fyde_command(runtime, cfg, disk=None):
    mode=cfg.get('FydeMode') or 'live'
    if mode not in ('live','install','retry','disk') or (mode=='live')!=(disk is None):
        raise ValueError('启动参数与系统盘不匹配')
    if mode!='disk':
        image=Path(cfg['Target'])
        if not image.is_absolute() or image.suffix.lower() not in ('.bin','.img') or not image.is_file():
            raise ValueError('请提供已解压的本地 FydeOS RAW 镜像')
        with image.open('rb') as stream:
            stream.seek(512)
            if stream.read(8)!=b'EFI PART':
                raise ValueError('没有找到 GPT，请检查 FydeOS PC 镜像')
    share=runtime/'share'
    code=share/'edk2-x86_64-code.fd'
    if not code.is_file():
        raise ValueError('缺少 QEMU 的 x86_64 UEFI 固件')
    tcg=cfg.get('TCG')
    cmd=[runtime/'qemu-system-x86_64.exe','-L',share,'-name','FydeOS '+mode,
         '-machine','q35','-accel','tcg' if tcg else 'whpx','-cpu','max' if tcg else WHPX_CPU,
         '-m',str(cfg['RAM']*1024),'-smp',str(cfg['CPU']),
         '-drive','if=pflash,unit=0,format=raw,readonly=on,file='+str(code).replace(',',',,'),
         '-device','uefi-vars-x64','-vga','std','-device','qemu-xhci,id=xhci',
         '-device','usb-tablet,bus=xhci.0','-device','usb-kbd,bus=xhci.0',
         '-display',cfg.get('Backend') or 'sdl','-nic','none' if cfg.get('Offline') else 'user,model=e1000e',
         '-qmp','stdio','-serial','file:serial.log']
    if disk:
        cmd+=['-drive','if=none,id=system,format=qcow2,file='+str(disk).replace(',',',,'),
              '-device','ide-hd,drive=system,bus=ide.0,serial=GBOSFYDE,bootindex='+('1' if mode=='disk' else '2')]
    if mode!='disk':
        cmd+=['-drive','if=none,id=live,format=raw,snapshot=on,file='+str(image).replace(',',',,'),
              '-device','usb-storage,drive=live,bus=xhci.0,removable=on,bootindex=1' if disk else 'ide-hd,drive=live,bus=ide.0,bootindex=1']
    return cmd + (['-full-screen'] if cfg.get('Full') else [])


def fyde_live(root,cfg):
    ensure_qemu(root,cfg['China'],bool(cfg.get('DirectGit')))
    runtime=find_qemu(root)
    mode=cfg.get('FydeMode') or 'live'
    if mode!='disk':
        cfg['Target']=fyde_image(root,cfg['Target'])
        fyde_command(runtime,dict(cfg,FydeMode='live'))
    disk=fyde_disk(root,runtime/'qemu-img.exe','disk' if mode=='retry' else mode,cfg.get('FydeSize',64))
    marker=root/'.fyde-unclean'
    control=Path(task_file+'.power')
    while True:
        cmd=fyde_command(runtime,cfg,disk)
        session=root/'fyde-logs'/str(time.time_ns())
        session.mkdir(parents=True)
        print('FydeOS',mode,'日志',session)
        control.unlink(missing_ok=True)
        if disk:
            marker.write_text(session.name)
        begin('boot','正在启动 FydeOS')
        with (session/'qemu.log').open('wb') as log:
            with subprocess.Popen(cmd,cwd=session,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                  stderr=log,bufsize=0) as proc:
                try:
                    again=monitor(proc,control,session/'serial.log',report)
                except UnconfirmedShutdown:
                    if disk:
                        raise
                    print('临时试用已结束，更改已丢弃')
                    return
        if disk:
            marker.unlink(missing_ok=True)
        if not again or mode!='disk':
            return


def launch_backend(root, exe, cfg):
    if cfg.get('HostFingerprint'):
        folder = root/'prepared'
        force = (folder/'.unclean-virgl').exists() and not (folder/'userdata-virgl.sleep').exists()
        chosen = preflight(root, exe, cfg, force=force)
        if chosen in ('gtk', 'sdl') and (not cfg.get('Backend') or chosen == cfg['Backend']):
            return chosen
    return gpu_backend(exe, cfg.get('Backend'))


def preflight(root, exe, cfg, force=False):
    kernel = root/'prepared/kernel'
    path = root/'compatibility.json'
    try:
        history = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(history,list):
            history=[]
    except (OSError, ValueError):
        history=[]
    profile = {k:cfg.get(k) for k in ('CPU','StandardXSAVE','TCG','Backend','HostFingerprint')}
    profile.update(kernel=digest(kernel),qemu=digest(exe),probe=2,screen=cfg.get('Screen'),ram=cfg.get('RAM'))
    last = next((item for item in reversed(history) if isinstance(item,dict) and item.get('profile')==profile),{})
    now=int(time.time())
    if not force and last.get('passed') is True and type(last.get('time')) is int and 0<=now-last['time']<86400:
        print('复用 24 小时内通过的内核与图形初始化测试')
        return last.get('backend')
    entry=dict(profile=profile,time=now,passed=False)
    try:
        chosen=graphics_test(exe,kernel,cfg)
        if chosen in ('gtk','sdl'):
            entry['backend']=chosen
        entry['passed']=True
        return entry.get('backend')
    finally:
        entry['phase']=phase
        tmp = path.with_suffix('.new')
        try:
            tmp.write_text(json.dumps(history[-19:]+[entry]),encoding='utf-8')
            tmp.replace(path)
        except OSError:
            print('未保存兼容性记录，下次将重新测试')


def growth_plan(head, tail, gib):
    import struct, zlib
    sectors=struct.unpack_from('<Q',head,544)[0]+1
    if len(head)!=34*512 or len(tail)!=33*512 or struct.unpack_from('<II',head,592)!=(128,128):
        raise ValueError('不支持的 GPT 布局')
    table=bytearray(head[1024:])
    slots=[i for i in range(128) if table[i*128+56:(i+1)*128].decode('utf-16le','replace').rstrip(chr(0))=='userdata']
    if len(slots)!=1:
        raise ValueError('未找到唯一 userdata')
    pos=slots[0]*128+32
    start,end=struct.unpack_from('<QQ',table,pos)
    old=(end-start+1)//2097152
    check_data_layout(head,tail,sectors,old)
    if not 1<=old<gib<=1024:
        raise ValueError('请输入大于当前数据分区且不超过 1024 GiB 的容量')
    total=start+gib*2097152+33
    struct.pack_into('<Q',table,pos+8,total-34)
    def header(src, current, other, lba):
        h=bytearray(src)
        struct.pack_into('<QQ',h,24,current,other)
        struct.pack_into('<Q',h,48,total-34)
        struct.pack_into('<Q',h,72,lba)
        struct.pack_into('<I',h,88,zlib.crc32(table))
        struct.pack_into('<I',h,16,0)
        struct.pack_into('<I',h,16,zlib.crc32(h[:92]))
        return h
    mbr=bytearray(head[:512])
    struct.pack_into('<I',mbr,458,total-1)
    front=mbr+header(head[512:1024],1,total-1,2)+table
    back=table+header(tail[-512:],total-1,1,total-33)
    check_data_layout(front,back,total,gib)
    return total,sectors,start,front,back


def grow_android(root, cfg, tool, disk, size):
    import struct
    gib=int(cfg['Target'])
    with tempfile.TemporaryDirectory(dir=disk.parent,prefix='.grow-') as tmp:
        stage=Path(tmp)
        def read(skip,count):
            # qemu-img dd counts input blocks including skipped blocks on some builds.
            out=stage/'read'
            disk_op(tool,'dd','-f','qcow2','if='+str(disk),'of='+str(out),'bs=512',
                    'skip='+str(skip),'count='+str(skip+count))
            with out.open('rb') as f:
                return f.read(count*512)
        head=read(0,34)
        sectors=struct.unpack_from('<Q',head,544)[0]+1
        if not 68<sectors<=size//512 or size>2048*1024**3:
            raise ValueError('无法确认数据盘边界')
        if sectors*512!=size:
            raise ValueError('检测到分区表外的空间，为保护旧数据已停止')
        total,old,start,front,back=growth_plan(head,read(sectors-33,33),gib)
        sb=read(start+2,2)
        if sb[56:58]==b'\x53\xef':
            fs='ext4'
        elif sb[:4]==b'\x10\x20\xf5\xf2':
            fs='f2fs'
        else:
            raise ValueError('无法识别明文 ext4 或 F2FS，可能已加密，保留原盘')
        packages={k:v for k,v in GPU_PACKAGES.items() if k!='erofs-utils'}
        packages.update(GROW_PACKAGES)
        cache=root/'downloads/gpu-tools'
        cache.mkdir(parents=True,exist_ok=True)
        files=[]
        for name,(path,sha) in packages.items():
            report('正在校验离线扩容工具 '+name)
            sources=[('Debian','https://deb.debian.org/debian/'+path),
                     ('Debian 归档','https://snapshot.debian.org/archive/debian/20261214T000000Z/'+path)]
            if cfg.get('China'):
                sources[:0]=debian_mirrors(path)
            files.append(cache/(sha+'.deb'))
            download(files[-1],sources,sha)
        disk_op(tool,'resize','-f','qcow2',disk,str(total*512))
        # Only expose the temporary copy. The guest sees no network or host folders.
        init=b"""#!/bin/busybox sh
export PATH=/bin
/bin/busybox --install -s /bin
set -eu
trap 'echo GBOS_GROW_FAILED; poweroff -f' EXIT
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs devtmpfs /dev
insmod /blk.ko
for i in $(seq 1 30); do [ -b /dev/vda ] && break; sleep 1; done
grep -q gbgrow /sys/block/vda/serial
"""
        exe=tool.with_name('qemu-system-x86_64.exe')
        def boot(script,offset,length,blobs=None):
            gpu_ramdisk(stage,None,files,init+script.encode()+b'\nsync\necho GBOS_GROW_OK\ntrap - EXIT\npoweroff -f\n',blobs)
            cmd=[exe,'-machine','q35','-accel','tcg','-cpu','max','-m','1024','-nodefaults',
                 '-display','none','-nic','none','-no-reboot','-serial','file:console','-kernel','kernel',
                 '-initrd','init.gz','-append','console=ttyS0 quiet panic=1 rdinit=/init',
                 '-blockdev','driver=qcow2,file.driver=file,file.filename=../'+disk.name+',node-name=copy',
                 '-blockdev',f'driver=raw,file=copy,offset={offset},size={length},node-name=slice',
                 '-device','virtio-blk-pci,drive=slice,serial=gbgrow']
            if (exe.parent/'share').is_dir():
                cmd[1:1]=['-L',exe.parent/'share']
            (stage/'console').unlink(missing_ok=True)
            subprocess.run(cmd,cwd=stage,check=True,timeout=3600)
            log=(stage/'console').read_bytes()[-4096:]
            print(log.decode('utf8','replace'))
            if b'GBOS_GROW_OK' not in log.splitlines():
                raise RuntimeError('离线扩容未通过校验，原盘未修改')
        report('正在调整副本 GPT 主备表')
        boot(f"""dd if=/front of=/dev/vda bs=512
dd if=/dev/zero of=/dev/vda bs=512 seek={old-33} count=33
dd if=/back of=/dev/vda bs=512 seek={total-33}""",0,total*512,{'front':front,'back':back})
        report('正在离线检查并扩大 '+fs)
        script={'ext4':"""e2fsck -fn /dev/vda
resize2fs /dev/vda
e2fsck -fn /dev/vda""",'f2fs':"""[ -x /bin/resize.f2fs ] || ln -s fsck.f2fs /bin/resize.f2fs
fsck.f2fs -f /dev/vda
resize.f2fs /dev/vda
fsck.f2fs -f /dev/vda"""}[fs]
        boot(script,start*512,gib*1024**3)
        check_data_layout(read(0,34),read(total-33,33),total,gib)
        new=read(start+2,2)
        if fs=='ext4':
            blocks=struct.unpack_from('<I',new,4)[0]+(struct.unpack_from('<I',new,336)[0]<<32)
            length=blocks*(1024<<struct.unpack_from('<I',new,24)[0])
            valid=new[56:58]==sb[56:58] and new[104:120]==sb[104:120] and length==gib*1024**3
        else:
            length=struct.unpack_from('<Q',new,36)[0]*4096
            valid=new[:4]==sb[:4] and new[108:124]==sb[108:124] and gib*1024**3-2**21<=length<=gib*1024**3
        if not valid:
            raise ValueError('文件系统标识或容量校验失败，保留原盘')


def maintain_disk(root, cfg, tool, expand):
    folder = root/'prepared'
    suffix = '' if cfg.get('SoftwareGPU',True) else '-virgl'
    user = folder/('userdata'+suffix+'.qcow2')
    base = folder/('base'+suffix+'.qcow2')
    if (folder/('.unclean'+suffix)).exists() or user.is_symlink() or not user.is_file():
        raise ValueError('请先正常启动并关机')
    grow=expand=='grow'
    before = user.stat()
    info = json.loads(disk_op(tool,'info','-f','qcow2','--output=json',user))
    size = info['virtual-size']
    target = int(cfg['Target']) * 1024**3 if expand else size
    if expand and not grow and not size < target <= 2048*1024**3:
        raise ValueError('新容量须大于当前容量且不超过 2048 GiB')
    if shutil.disk_usage(folder).free < before.st_size*2 + 1024**3:
        raise OSError(28,'空间不足，请为临时副本和快照留出空间')
    vault_action(root,'snapshot',dict(cfg,Label='扩容前' if expand else '压缩前'),tool,report)
    candidate=folder/('.maint-'+str(time.time_ns())+'.tmp')
    try:
        options=[]
        if info.get('backing-filename'):
            options=['-B',base.name,'-F','qcow2']
        report('正在生成磁盘副本')
        disk_op(tool,'convert','-f','qcow2','-O','qcow2',*options,user,candidate)
        if expand and not grow:
            disk_op(tool,'resize','-f','qcow2',candidate,str(target))
        disk_op(tool,'check','-f','qcow2',candidate)
        disk_op(tool,'compare','-f','qcow2','-F','qcow2',user,candidate)
        if grow:
            grow_android(root,cfg,tool,candidate,size)
            disk_op(tool,'check','-f','qcow2',candidate)
        current = user.stat()
        if (before.st_size,before.st_mtime_ns)!=(current.st_size,current.st_mtime_ns):
            raise ValueError('操作期间源盘发生变化')
        if not expand and candidate.stat().st_size>=before.st_size:
            print('没有额外可回收空间，保留原盘')
            return
        candidate.replace(user)
        print('磁盘校验通过，原文件字节数',before.st_size,'当前',user.stat().st_size)
    finally:
        candidate.unlink(missing_ok=True)


def repair_qemu(root, cfg):
    dest=root/('qemu-'+QEMU_BUILD)
    old=root/('qemu-backup-'+str(time.time_ns()))
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage=Path(tmp)
        fresh=portable_qemu(stage,cfg['China'],bool(cfg.get('DirectGit')))
        if dest.exists():
            dest.rename(old)
        try:
            fresh.rename(dest)
        except Exception:
            if old.exists():
                old.rename(dest)
            raise


def clone_virgl(root, action, cfg):
    from repair_virgl import repair
    tool_dir = find_qemu(root)
    if not tool_dir:
        begin('qemu','正在为副本准备新版 QEMU')
        ensure_qemu(root,cfg['China'],bool(cfg.get('DirectGit')))
        tool_dir = find_qemu(root)
        if not tool_dir:
            raise ValueError('未找到新版 QEMU')
    def build(clone, tool):
        prepare_gpu(clone, tool, dict(cfg,BluetoothID=action!='clone-vulkan'), pastel=action in ('clone-pastel','clone-vulkan'))
    begin('clone','正在检查 VirGL 副本来源')
    repair(root,Path(cfg['Target']),tool_dir/'qemu-img.exe',build,report)


def run(root, action, cfg):
    for suffix,mode in [('', 'launch'),('-virgl','virgl')]:
        if (root/'prepared'/('userdata'+suffix+'.sleep')).exists() and action not in (mode,'gpucheck'):
            raise ValueError('请先按原图形模式恢复休眠会话，正常关机后再维护磁盘或切换模式')
    if action in ('clone-bt','clone-pastel','clone-vulkan'):
        return clone_virgl(root,action,cfg)
    if action=='repair':
        begin('qemu','正在重装校验过的 QEMU')
        repair_qemu(root,cfg)
        return
    if action=='rollback':
        begin('scripts','恢复经过验证的上游脚本')
        recover_components(root)
        install_code(root,False,cfg['China'],bool(cfg.get('DirectGit')),reset=True)
        return
    if action == 'fyde':
        begin('qemu','正在准备 FydeOS 启动环境')
        return fyde_live(root, cfg)
    if any((root/'prepared'/flag).exists() for flag in ('.unclean','.unclean-virgl')) and not find_qemu(root):
        begin('qemu', '正在准备磁盘检查工具')
        ensure_qemu(root, cfg['China'], bool(cfg.get('DirectGit')))
    guard_disk(root)
    recover_components(root)
    if action in ('recycle','purge','undelete','snapshot','verify','backup','restore','import-backup'):
        qemu = find_qemu(root)
        if not qemu:
            raise RuntimeError('请先准备 QEMU')
        return vault_action(root, action, cfg, qemu/'qemu-img.exe', report)
    if action in ('compact','expand','grow'):
        ensure_qemu(root,cfg['China'],bool(cfg.get('DirectGit')))
        return maintain_disk(root,cfg,find_qemu(root)/'qemu-img.exe','grow' if action=='grow' else action=='expand')
    if action == 'migrate':
        qemu = find_qemu(root)
        if not qemu:
            raise RuntimeError('请先启动一次虚拟机以准备 QEMU')
        migration(root, Path(cfg['Target']), qemu/'qemu-img.exe', report)
        return
    if action == 'gpucheck':
        begin('qemu','检查并更新 QEMU')
        ensure_qemu(root, cfg['China'], bool(cfg.get('DirectGit')))
        folder = find_qemu(root)
        exe=folder/'qemu-system-x86_64.exe'
        backend=preflight(root,exe,cfg,force=True)
        begin('gl_test','正在用临时客体测试当前加速器和 VirGL 跨进程恢复')
        result=sleep_diagnosis(exe,cfg,backend)
        print(result)
        report(result,SleepProbe=result)
        return
    before_swap = None
    disks = []
    if action=='update':
        folder = root/'prepared'
        disks = [suffix for suffix in ('', '-virgl')
                 if (folder/('userdata'+suffix+'.qcow2')).is_file()]
        dirty = ['VirGL' if suffix else '标准' for suffix in disks
                 if (folder/('.unclean'+suffix)).exists()]
        if dirty:
            raise UnconfirmedShutdown('、'.join(dirty)+' 模式上次未正常关机。请依次用对应模式启动，等待磁盘检查完成后在系统内正常关机，再更新组件。')
        if disks:
            ensure_qemu(root,cfg['China'],bool(cfg.get('DirectGit')))
            tool = find_qemu(root)/'qemu-img.exe'
            def before_swap():
                current = [suffix for suffix in ('', '-virgl')
                           if (folder/('userdata'+suffix+'.qcow2')).is_file()]
                if current != disks:
                    raise ValueError('更新期间用户盘列表已变化，请重新检查更新')
                for suffix in disks:
                    begin('snapshot','正在创建组件更新前的恢复点')
                    vault_action(root,'snapshot',dict(cfg,SoftwareGPU=not suffix,Label='更新组件前'),
                                 tool,report)
    begin('scripts', '正在检查运行组件')
    install_code(root, action == 'update', cfg['China'], bool(cfg.get('DirectGit')), before_swap=before_swap)
    if not disks:
        begin('qemu', '正在准备 QEMU')
        ensure_qemu(root, cfg['China'], bool(cfg.get('DirectGit')))
    if action == 'update':
        return
    runtime = find_qemu(root)
    def ready():
        return all((root / 'prepared' / name).is_file() for name in DISKS)
    if not ready():
        cache = root / 'downloads'
        cache.mkdir(exist_ok=True)
        print('检查本地 Googlebook 恢复镜像 · 16452207，校验通过后直接复用')
        begin('image', '正在检查恢复镜像')
        archive=cache/'ruby-recovery.zip'
        shared=None if archive.is_file() else shared_archive(cfg)
        try:
            if shared is None:
                recovery(archive,cfg)
            else:
                print('本次只读复用其他实例的恢复包，用户盘独立')
            print('恢复镜像 SHA-256 校验通过，正在准备虚拟磁盘…')
            begin('disk', '正在准备虚拟磁盘')
            assemble_disk(root,shared or archive,runtime/'qemu-img.exe',cfg.get('DataGiB') or 16)
        finally:
            if shared is not None:
                shared.close()
        if not ready():
            raise RuntimeError('磁盘准备不完整，请检查安装日志')
    if action == 'virgl':
        if not (root/'prepared/base-virgl.qcow2').is_file() and not cfg.get('BuildGPU'):
            raise ValueError('请重新确认构建 VirGL 图形镜像')
        begin('gpu_device','正在检查 QEMU 的 VirGL 设备与显示后端')
        gpu_dir = runtime
        backend = launch_backend(root, gpu_dir/'qemu-system-x86_64.exe', cfg)
        prepare_gpu(root, gpu_dir/'qemu-img.exe', cfg)
        if not all((root/'prepared'/name).is_file() for name in DISKS):
            raise ValueError('标准安装不完整')
    if action in ('launch','virgl'):
        if cfg.get('DirectFiles') or cfg.get('Battery') or cfg.get('ProbeRenderer'):
            begin('battery','准备 Android ADB 工具')
            try:
                cfg['ADB'] = battery_tools(root)
            except (OSError,DownloadError,KeyError,zipfile.BadZipFile) as err:
                print('ADB 工具不可用，本次跳过相关功能',err)
                cfg['DirectFiles'] = cfg['Battery'] = cfg['ProbeRenderer'] = False
        print('启动 Googlebook，关闭虚拟机后可更新组件。')
        begin('boot', '已调用启动程序，请查看 QEMU 窗口')
        args = [sys.executable,'-u','launcher/launch_googlebook.py',
                '--qemu',str(runtime/'qemu-system-x86_64.exe'),'--cpus',str(cfg['CPU']),
                '--memory-mb',str(cfg['RAM']*1024),'--resolution',cfg['Screen']]
        if cfg.get('Offline'):
            args.append('--offline')
        if action != 'virgl' and cfg.get('Backend'):
            args.extend(['--display-backend',cfg['Backend']])
        if cfg.get("NoAudio"):
            args.append("--no-audio")
        if cfg.get('TCG'):
            args.extend(['--accel','tcg','--cpu','max'])
            print('已选择 TCG 软件模拟，启动可能需要较长时间。')
        if action == 'virgl':
            args.extend(['--gpu','virgl','--display-backend',backend])
        if cfg['Full']:
            args.append('--fullscreen')
        try:
            cfg['_adb_prepare']=lambda: battery_tools(root,live=True)
            launch_vm(root, args, runtime/'qemu-img.exe', task_file, report, hardware=cfg, standard_xsave=bool(cfg.get('StandardXSAVE') and not cfg.get('TCG')))
        except (OSError, RuntimeError, subprocess.SubprocessError):
            if action=='virgl':
                try:
                    (root/'compatibility.json').unlink(missing_ok=True)
                except OSError:
                    pass
            raise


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
