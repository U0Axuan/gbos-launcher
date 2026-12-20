"""Offline Bluetooth repair for a separate copy of a managed GBOS VM."""
import argparse
import json
import os
from pathlib import Path
from vault import fingerprint, stamp
import tempfile

import manager
from gpu_builder import gpu_region
from vmops import disk_op, migration, check_mobile_virgl


# BEGIN CLONE CORE
def compare_region(tool, left, right, offset, length):
    if not length:
        return
    # Compare guest-visible bytes, independent of qcow2 allocation depth.
    def digest(path, start, count, raw):
        name = str(path.absolute()).replace(',', ',,')
        spec = (f'driver=raw,offset={start},size={count},file.driver=qcow2,'
                f'file.file.driver=file,file.file.filename={name}')
        disk_op(tool,'dd','--image-opts','if='+spec,'of='+str(raw),'bs=1048576')
        if raw.stat().st_size != count:
            raise ValueError('区域读取不完整')
        result = fingerprint(raw)
        raw.unlink()
        return result
    chunk = 512 << 20
    with tempfile.TemporaryDirectory(dir=left.parent) as temp:
        raw = Path(temp)/'slice.raw'
        for start in range(offset,offset+length,chunk):
            count = min(chunk,offset+length-start)
            if digest(left,start,count,raw) != digest(right,start,count,raw):
                raise ValueError(f'磁盘区域不一致，偏移 {start}，长度 {count}')


def layout(tool, path, scratch):
    from uuid import uuid4
    head = scratch / uuid4().hex
    disk_op(tool, 'dd', '-f', 'qcow2', 'if='+str(path), 'of='+str(head), 'bs=512', 'count=34')
    return gpu_region(head.read_bytes())


def disk_size(tool, path, parent):
    info = json.loads(disk_op(tool,'info','-f','qcow2','--output=json',path))
    if (info.get('backing-filename') != parent or info.get('data-file')
            or info.get('snapshots') or info.get('encrypted')):
        raise ValueError('磁盘依赖不符，或含内部快照、外部数据文件或加密')
    return info['virtual-size']


def repair(root, target, tool, build, progress=None):
    root, target = root.resolve(), target.absolute()
    resolved = target.resolve()
    if (target.exists() or target.is_symlink() or resolved == root or
            root in resolved.parents or resolved in root.parents):
        raise ValueError('请选择原目录之外、尚不存在的目标目录')
    src = root/'prepared'
    if any(src.glob('*.sleep')) or any(src.glob('.unclean*')):
        raise ValueError('请先恢复休眠并正常关机')
    if (root/'.version').read_text().strip() != manager.PIN:
        raise ValueError('上游版本不匹配')
    if src.is_symlink() or any(p.is_symlink() for p in src.glob('*.qcow2')):
        raise ValueError('不支持磁盘链接')
    sources = [src/name for name in ('base.qcow2','base-virgl.qcow2','userdata-virgl.qcow2')]
    before = stamp(sources)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.gbos-bt-') as tmp:
        scratch = Path(tmp)
        clone = scratch/'VM'
        migration(root,clone,tool,progress or (lambda msg,**kw: print(msg,flush=True)))
        folder = clone/'prepared'
        base = folder/'base-virgl.qcow2'
        user = folder/'userdata-virgl.qcow2'
        size = disk_size(tool,user,base.name)
        base_size = disk_size(tool,base,'base.qcow2')
        off, length = layout(tool,folder/'base.qcow2',scratch)
        if (off+length > min(size,base_size) or
                any(layout(tool,p,scratch)!=(off,length) for p in (base,user))):
            raise ValueError('厂商分区位置不一致')
        # Refuse to discard any guest-side modifications inside GBVENDOR.
        compare_region(tool,user,base,off,length)
        user.rename(scratch/user.name)
        base.rename(scratch/base.name)
        if (clone/'snapshots-virgl').exists():
            (clone/'snapshots-virgl').rename(scratch/'old-points')
        build(clone,tool)
        if disk_size(tool,base,'base.qcow2') != base_size:
            raise ValueError('新基础盘容量不一致')
        (scratch/user.name).rename(user)
        if progress:
            progress('正在逐段核验厂商分区和用户数据')
        check_mobile_virgl(folder,tool)
        if disk_size(tool,user,base.name) != size:
            raise ValueError('用户盘容量变化')
        compare_region(tool,user,base,off,length)
        for start,count in ((0,off),(off+length,size-off-length)):
            compare_region(tool,user,src/user.name,start,count)
        if before != stamp(sources) or any(src.glob('.unclean*')) or any(src.glob('*.sleep')):
            raise ValueError('复制期间源磁盘状态发生变化，未生成副本')
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        clone.rename(target)


# END CLONE CORE
def main():
    parser = argparse.ArgumentParser(description='在新目录重建 VirGL 蓝牙服务配置，保留原 VM')
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--china',action='store_true')
    parser.add_argument('--pastel',action='store_true',help='仅在副本保留原厂 SwiftShader 软件 Vulkan，继续使用 Mesa EGL')
    args = parser.parse_args()
    root = args.source.resolve(strict=True)
    runtime = manager.find_qemu(root)
    if not runtime:
        raise ValueError('未找到启动器管理的 QEMU')
    def build(clone,tool):
        print('正在获取构建工具并重建副本的 VirGL 基础盘',flush=True)
        manager.prepare_gpu(clone,tool,dict(China=args.china,BluetoothID=True),pastel=args.pastel)
    with (root/'.busy').open('a+b') as lock:
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        repair(root,args.target,runtime/'qemu-img.exe',build)
    if args.pastel:
        print('副本已配置软件 Vulkan。启动后请用 adb shell cmd gpu vkjson 验证设备枚举。')
    print('副本校验完成。旧 VirGL 快照保留在原目录。请在副本中选择蓝牙适配器并验证配对。')


if __name__ == '__main__':
    main()
