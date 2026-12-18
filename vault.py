"""Offline recovery points for the managed standard disk."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

from vmops import check_disks, disk_op


def fingerprint(path):
    h = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(4 << 20), b''):
            h.update(block)
    return h.hexdigest()


def image_info(tool, path):
    info = json.loads(disk_op(tool, 'info', '-f', 'qcow2', '--output=json', path))
    if info.get('data-file') or info.get('format-specific', {}).get('data', {}).get('data-file'):
        raise ValueError('不支持外部数据文件')
    return info


def stamp(paths):
    return [(p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else None for p in paths]


def validate_point(tool, folder, base, base_hash, kind):
    data = folder/'disk.qcow2'
    manifest = folder/'point.json'
    if any(p.is_symlink() for p in (folder, data, manifest)) or manifest.stat().st_size > 8192:
        raise ValueError('恢复点目录无效')
    meta = json.loads(manifest.read_text(encoding='utf-8'))
    if meta.get('schema') != 1 or meta.get('kind') != kind or meta.get('base') != base_hash:
        raise ValueError('恢复点类型或基础盘版本不一致，已停止')
    if data.stat().st_size != meta['size'] or fingerprint(data) != meta['sha256']:
        raise ValueError('恢复点 SHA-256 校验失败，原盘未改动')
    info = image_info(tool, data)
    backing = info.get('backing-filename')
    if backing and (base_hash=='fyde-standalone-v1' or kind == 'full' or (folder/backing).resolve() != base.resolve()):
        raise ValueError('发现非预期的磁盘依赖，已停止')
    disk_op(tool, 'check', '-f', 'qcow2', data)
    return data


def save_point(tool, parent, base, user, base_hash, name, kind, report):
    parent.mkdir(parents=True, exist_ok=True)
    if not user.is_file():
        raise ValueError('请先启动一次并正常关机')
    if parent.is_symlink():
        raise ValueError('请选择普通目录')
    inputs = [base,user]
    if base.name == 'base-virgl.qcow2':
        inputs.append(base.with_name('base.qcow2'))
    original = stamp(inputs)
    key = time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
    destination = parent/key
    with tempfile.TemporaryDirectory(dir=parent, prefix='.stage-') as tmp:
        # Keep staging and final images at the same depth for relative backing paths.
        stage = Path(tmp)
        data = stage/'disk.qcow2'
        report('正在合并独立磁盘' if kind == 'full' else '正在创建关机快照')
        options = []
        if kind == 'delta' and image_info(tool,user).get('backing-filename'):
            options = ['-B',os.path.relpath(base,stage),'-F','qcow2']
        disk_op(tool,'convert','-f','qcow2','-O','qcow2',*options,user,data)
        report('核对磁盘内容与 SHA-256')
        disk_op(tool,'compare','-f','qcow2','-F','qcow2',user,data)
        meta = dict(schema=1,kind=kind,name=name[:48],created=time.strftime('%Y-%m-%d %H:%M:%S'),
                    base=base_hash,size=data.stat().st_size,sha256=fingerprint(data))
        (stage/'point.json').write_text(json.dumps(meta,ensure_ascii=False),encoding='utf-8')
        validate_point(tool,stage,base,base_hash,kind)
        if original != stamp(inputs):
            raise ValueError('源盘发生变化，未发布恢复点')
        stage.rename(destination)
    print('已保存恢复点',destination)
    return destination


def vault_action(root, action, cfg, tool, report):
    folder = root/'prepared'
    base, user = folder/'base.qcow2', folder/'userdata.qcow2'
    fyde=cfg.get('FydeMode')=='vault'
    virgl = not fyde and cfg.get('SoftwareGPU') is False
    if fyde:
        folder=root
        user=base=root/'fyde-system.qcow2'
        if user.is_symlink() or (root/'.fyde-unclean').exists():
            raise ValueError('请使用原系统盘正常关机后重试')
    if virgl:
        base, user = folder/'base-virgl.qcow2', folder/'userdata-virgl.qcow2'
    if (folder/('.unclean-virgl' if virgl else '.unclean')).exists():
        raise ValueError('请完成异常磁盘检查并正常关机后重试')
    store = root/('fyde-snapshots' if fyde else 'snapshots-virgl' if virgl else 'snapshots')
    if store.is_symlink() or store.resolve().parent != root.resolve():
        raise ValueError('快照路径无效')
    if action in ('recycle','undelete','purge'):
        key = cfg['Point']
        if not re.fullmatch('[0-9]{8}-[0-9]{6}-[a-f0-9]{8}',key):
            raise ValueError('恢复点编号无效')
        src, dest = store/key, store/('bin-'+key)
        if action != 'recycle':
            src, dest = dest, src
        manifest, disk = src/'point.json', src/'disk.qcow2'
        for path in (store, src, manifest, disk):
            if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0) & 0x400:
                raise ValueError('不支持链接或重解析点')
        if (set(src.iterdir()) != {manifest,disk} or not disk.is_file()
                or not manifest.is_file() or manifest.stat().st_size > 8192):
            raise ValueError('快照目录包含异常文件，已停止')
        meta = json.loads(manifest.read_text(encoding='utf-8'))
        if meta.get('schema') != 1 or meta.get('kind') != 'delta':
            raise ValueError('快照清单异常')
        if action == 'purge':
            disk.unlink()
            manifest.unlink()
            src.rmdir()
            return
        if os.path.lexists(dest):
            raise ValueError('同名快照已存在')
        return src.rename(dest)
    report('只读检查当前磁盘')
    if virgl:
        for disk,parent in ((folder/'base.qcow2',None),(base,folder/'base.qcow2'),(user,base)):
            if disk == user and not disk.exists():
                continue
            backing = image_info(tool,disk).get('backing-filename')
            if backing and (not parent or (folder/backing).resolve()!=parent.resolve()):
                raise ValueError('VirGL 磁盘依赖异常，已停止')
            disk_op(tool,'check','-f','qcow2',disk)
    elif fyde:
        if image_info(tool,user).get('backing-filename'):
            raise ValueError('不支持依赖其他镜像的系统盘')
        disk_op(tool,'check','-f','qcow2',user)
    else:
        check_disks(folder,tool,True)
    inputs = [base,user] + ([folder/'base.qcow2'] if virgl else [])
    original = stamp(inputs)
    report('核对基础盘版本')
    base_hash = 'fyde-standalone-v1' if fyde else fingerprint(base)
    if virgl:
        chain = 'virgl:'+fingerprint(folder/'base.qcow2')+':'+base_hash
        base_hash = hashlib.sha256(chain.encode()).hexdigest()
    if action in ('snapshot','backup'):
        label = cfg.get('Label','').strip() or ('完整备份' if action=='backup' else '手动快照')
        parent = store
        if action == 'backup':
            parent = Path(cfg['Target']).resolve()
            if not parent.is_absolute() or parent==root.resolve() or root.resolve() in parent.parents:
                raise ValueError('完整备份必须放在当前 VM 目录外')
            parent = parent/'GBOS-Backups'
        return save_point(tool,parent,base,user,base_hash,label,
                          'full' if action=='backup' else 'delta',report)
    if action in ('restore','verify'):
        key = cfg['Point']
        if not re.fullmatch('[0-9]{8}-[0-9]{6}-[a-f0-9]{8}',key):
            raise ValueError('恢复点编号无效')
        point,kind = store/key,'delta'
    elif action == 'import-backup':
        point,kind = Path(cfg['Target']),'full'
    else:
        raise ValueError('不支持的操作')
    report('正在验证恢复点完整性')
    data = validate_point(tool,point,base,base_hash,kind)
    if action == 'verify':
        return
    if user.exists():
        save_point(tool,store,base,user,base_hash,'恢复前自动快照','delta',report)
    report('正在准备新用户盘，原盘尚未替换')
    candidate = folder/('.restore-'+uuid.uuid4().hex+'.tmp')
    try:
        if image_info(tool,data).get('backing-filename'):
            disk_op(tool,'convert','-f','qcow2','-O','qcow2','-B',base.name,'-F','qcow2',data,candidate)
        else:
            shutil.copyfile(data,candidate)
        disk_op(tool,'check','-f','qcow2',candidate)
        disk_op(tool,'compare','-f','qcow2','-F','qcow2',data,candidate)
        if original != stamp(inputs):
            raise ValueError('原盘发生变化，已取消替换')
        os.replace(candidate,user)
    finally:
        candidate.unlink(missing_ok=True)
    print('已恢复用户盘',point)
