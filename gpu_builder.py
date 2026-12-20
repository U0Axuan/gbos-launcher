"""Temporary, networkless EROFS build guest. No host directories or user disk."""
import gzip
import io
import lzma
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile
import tempfile
import zlib

GPU_PACKAGES = {
    'libgcc-s1': ('pool/main/g/gcc-14/libgcc-s1_14.2.0-19_amd64.deb',
        '3c71917b490d1a17aed43196a2787a256ecf060526cdb20216a74bedc061b150'),
    'busybox-static': ('pool/main/b/busybox/busybox-static_1.37.0-6+b9_amd64.deb',
        '598a3fd92bdafc34cd81196b2952ad36e910e47a4ecf162f8ce5e8e262598e53'),
    'erofs-utils': ('pool/main/e/erofs-utils/erofs-utils_1.8.6-1_amd64.deb',
        '81042b8c0c3eb63699aa7d0763dceedc675a747d9f5cfebf914b4160233f411e'),
    'libc6': ('pool/main/g/glibc/libc6_2.41-12+deb13u5_amd64.deb',
        'b59b0625cd1a791375d40dab23a4d5d3d0641e3d0a773501becdc3725b7f99cf'),
    'libdeflate0': ('pool/main/libd/libdeflate/libdeflate0_1.23-2_amd64.deb',
        '5fe37fb79d53f5c91da6ba3ac4c1a8453e1f2b1ff0e0ea45189c5338bbfdbf82'),
    'libselinux1': ('pool/main/libs/libselinux/libselinux1_3.8.1-1_amd64.deb',
        '68bb8d32bd8d6d7d2f5952a169db03d1484b46ae1e52abccdec42a19dccea5d5'),
    'libzstd1': ('pool/main/libz/libzstd/libzstd1_1.5.7+dfsg-1_amd64.deb',
        '2f6a2aeacfc925eba8b00ac9139bc4bfccf8cacb09eb93de067074b26948eef9'),
    'linux-image-6.12.117+deb13-cloud-amd64': ('pool/main/l/linux-signed-amd64/linux-image-6.12.117+deb13-cloud-amd64_6.12.117-1_amd64.deb',
        'e9893e5295d0549b8852611f12a4b8b5f6cc4b8128dcc2086b9847793b904ab7'),
    'liblz4-1': ('pool/main/l/lz4/liblz4-1_1.10.0-4_amd64.deb',
        'c31ec4c7c82755a38b2f3fe066fc0c5518cc91a601a268fbcd19bdacb1f22e1e'),
    'libpcre2-8-0': ('pool/main/p/pcre2/libpcre2-8-0_10.46-1~deb13u3_amd64.deb',
        'e226f661d918f04daf38cdbc4806b7ed7d6ef95c7eb0ade692fc350e31970040'),
    'libuuid1': ('pool/main/u/util-linux/libuuid1_2.41.5-0+deb13u1_amd64.deb',
        'c1bf4c4c3ff48c57fabf93307dfb56996b60cfa33927afc4158b5db36fb2721e'),
    'libxxhash0': ('pool/main/x/xxhash/libxxhash0_0.8.3-2_amd64.deb',
        '81da7064d56fc044f5db4bb3c1e80ff50a4986dcbbf80d958eeca565b44c157f'),
    'liblzma5': ('pool/main/x/xz-utils/liblzma5_5.8.1-1+deb13u2_amd64.deb',
        'b38acab30f295bf1066a6632e31cbd0a1980f2924b38040cda131d5dea5384ec'),
    'zlib1g': ('pool/main/z/zlib/zlib1g_1.3.dfsg+really1.3.1-1+deb13u1_amd64.deb',
        '8c27c342230503b73dfde629642c3b352e87b554e06d60cf58772f236a305ceb'),
}

GROW_PACKAGES = {
    'e2fsprogs': ('pool/main/e/e2fsprogs/e2fsprogs_1.47.2-3+b12_amd64.deb', 'e9e638eb3e22b5f14d01ce0b28aa512a5a22fcc0e70d1c733444579b67ea236b'),
    'libext2fs2t64': ('pool/main/e/e2fsprogs/libext2fs2t64_1.47.2-3+b12_amd64.deb', '9f5783fa48239e42260d41846fbc6c8b19c233251063524456096195660eaa09'),
    'libcom-err2': ('pool/main/e/e2fsprogs/libcom-err2_1.47.2-3+b12_amd64.deb', 'bd43e020b8fed399db3eebf098111f10fba4c436fff99ccad72cc7e27c9764ec'),
    'libss2': ('pool/main/e/e2fsprogs/libss2_1.47.2-3+b12_amd64.deb', 'c5d38d71984c1bf774c1254238636e605fc4e0dc24d853f709921eb740327f4a'),
    'libblkid1': ('pool/main/u/util-linux/libblkid1_2.41.5-0+deb13u1_amd64.deb', '81535f3c2c0efc732965907c8749103a0a26377c761622c9ce39b4c92dcde52f'),
    'f2fs-tools': ('pool/main/f/f2fs-tools/f2fs-tools_1.16.0-1.1+b1_amd64.deb', '2470227305f92e0399147bd5f74a4b1c423d081a61ce705c0e689f2b408ead9e'),
}

GPU_INIT = br"""#!/bin/busybox sh
export PATH=/bin
/bin/busybox --install -s /bin
set -eu
trap 'echo GBOS_BUILD_ERROR; poweroff -f' EXIT
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs devtmpfs /dev
insmod /blk.ko
for i in $(seq 1 30); do
    if [ -b /dev/vda ] && [ -b /dev/vdb ]; then break; fi
    sleep 1
done
test -b /dev/vdb
grep -q gbvendor /sys/block/vda/serial
grep -q gbscratch /sys/block/vdb/serial
echo GBOS_STAGE_SCRATCH
mke2fs -F /dev/vdb
mount -t ext4 /dev/vdb /work
cd /work
echo GBOS_STAGE_EXTRACT
mkdir vendor
fsck.erofs --extract=vendor /dev/vda
cd vendor
cat /plat_fc etc/selinux/vendor_file_contexts > /work/contexts
tar -xzf /mesa.tgz -C lib64
test -s lib64/egl/libEGL_mesa.so
test -s lib64/libgallium_dri.so
sed -i -e 's/^ro\.hardware\.egl=.*/ro.hardware.egl=mesa/' \
       -e '/^ro\.hardware\.vulkan=/d' \
       -e '/^ro\.hwui\.use_vulkan=/s/=.*/=false/' \
       -e '/^ro\.gfx\.angle\.supported=/s/=.*/=false/' \
       -e '/^debug\.renderengine\.graphite_desktop_optin=/s/=.*/=false/' \
       -e '/^ro\.surface_flinger\.has_wide_color_display=/s/=.*/=false/' \
       -e '/^ro\.surface_flinger\.has_HDR_display=/s/=.*/=false/' build.prop
grep -qx 'ro.hardware.egl=mesa' build.prop
rm -f lib64/hw/vulkan.intel.so
if [ -f /keep-pastel ]; then
    if ! test -s lib64/hw/vulkan.pastel.so; then
        echo GBOS_NO_PASTEL
        exit 1
    fi
    printf '\nro.hardware.vulkan=pastel\n' >> build.prop
    test "$(grep -c '^ro\.hardware\.vulkan=' build.prop)" = 1
else
    rm -f lib64/hw/vulkan.pastel.so
    rm -f etc/permissions/android.hardware.vulkan.*.xml etc/permissions/android.software.vulkan.deqp.level.xml
fi
if [ -f /keep-bluetooth ]; then
    test -s etc/init/bluetooth-service-desktop.rc
    test -s etc/vintf/manifest/bluetooth-service-desktop.xml
else
    : > etc/init/bluetooth-service-desktop.rc
    echo '<manifest version="9.0" type="device"/>' > etc/vintf/manifest/bluetooth-service-desktop.xml
    for name in bluetooth bluetooth_le; do
        echo '<permissions><unavailable-feature name="android.hardware.bluetooth"/><unavailable-feature name="android.hardware.bluetooth_le"/></permissions>' > "etc/permissions/android.hardware.$name.xml"
    done
fi
cd /work
echo GBOS_STAGE_PACK
mkfs.erofs -zlz4hc,12 -C65536 -T1230768000 --mount-point=/vendor --file-contexts=contexts gpu.erofs vendor
test "$(stat -c %s gpu.erofs)" -le "$(blockdev --getsize64 /dev/vda)"
dd if=gpu.erofs of=/dev/vda bs=1M
sync
fsck.erofs --extract /dev/vda
if [ -f /keep-bluetooth ]; then echo GBOS_BT_VENDOR_PRESERVED; fi
if [ -f /keep-pastel ]; then echo GBOS_PASTEL_OK; fi
echo GBOS_VENDOR_OK
trap - EXIT
poweroff -f
"""

GPU_LIBS = ('libext2fs.so.2','libe2p.so.2','libcom_err.so.2','libss.so.2','libblkid.so.1','libm.so.6','libgcc_s.so.1','libc.so.6', 'libselinux.so.1', 'libdeflate.so.0', 'liblz4.so.1',
            'liblzma.so.5', 'libpcre2-8.so.0', 'libuuid.so.1', 'libxxhash.so.0',
            'libzstd.so.1', 'libz.so.1')


def gpu_files(package):
    # Read only selected ordinary files from the verified Debian ar archive.
    with package.open('rb') as src:
        if src.read(8) != b'!<arch>\n':
            raise ValueError('无效的构建组件')
        while header := src.read(60):
            length = int(header[48:58])
            if header.startswith(b'data.tar.xz'):
                break
            src.seek(length + length % 2, 1)
        else:
            raise ValueError('缺少构建组件数据')
        with tarfile.open(fileobj=io.BytesIO(src.read(length)), mode='r|xz') as data:
            for item in data:
                if not item.isfile():
                    continue
                name = item.name.rsplit('/', 1)[-1]
                if name.startswith('vmlinuz-'):
                    yield 'kernel', data.extractfile(item).read()
                elif name == 'virtio_blk.ko.xz':
                    yield 'blk.ko', lzma.decompress(data.extractfile(item).read())
                elif name in ('busybox','fsck.erofs','mkfs.erofs','e2fsck','resize2fs','fsck.f2fs','resize.f2fs') and ('/bin/' in item.name or '/sbin/' in item.name):
                    yield 'bin/'+name, data.extractfile(item).read()
                elif name == 'ld-linux-x86-64.so.2':
                    yield 'lib64/'+name, data.extractfile(item).read()
                else:
                    for soname in GPU_LIBS:
                        if name == soname or name.startswith(soname+'.'):
                            yield 'lib/'+soname, data.extractfile(item).read()


def gpu_ramdisk(stage, assets, packages, init=GPU_INIT, blobs=None):
    with gzip.open(stage/'init.gz', 'wb', compresslevel=1) as out:
        index = 0
        def emit(name, payload=b'', mode=0o100755):
            nonlocal index
            index += 1
            path = name.encode()+b'\0'
            fields = (index,mode,0,0,1,0,len(payload),0,0,0,0,len(path),0)
            header = b'070701'+b''.join(b'%08x'%v for v in fields)+path
            out.write(header+b'\0'*(-len(header)%4))
            out.write(payload)
            out.write(b'\0'*(-len(payload)%4))
        for name in ('bin','lib','lib64','dev','proc','sys','work','tmp'):
            emit(name, mode=0o40755)
        for package in packages:
            for name, content in gpu_files(package):
                if name == 'kernel':
                    (stage/'kernel').write_bytes(content)
                else:
                    emit(name, content)
        emit('init', init)
        for name, content in (blobs or {}).items():
            emit(name,content,0o100644)
        if assets is None:
            emit('TRAILER!!!', mode=0)
            return
        emit('mesa.tgz', (assets/'mesa-virgl.tar.gz').read_bytes(), 0o100644)
        emit('plat_fc', zlib.decompress((assets/'plat_file_contexts.zlib').read_bytes()), 0o100644)
        emit('TRAILER!!!', mode=0)


def gpu_region(data):
    header = data[512:1024]
    if header[:8] != b'EFI PART' or len(header)!=512:
        raise ValueError('缺少 GPT 分区表')
    lba,count,size,crc = struct.unpack_from('<QIII', header,72)
    table = data[lba*512:lba*512+count*size]
    if size != 128 or len(table)!=count*size or zlib.crc32(table)!=crc:
        raise ValueError('GPT 分区表校验失败')
    ranges = []
    for i in range(0,len(table),size):
        entry=table[i:i+size]
        if entry[56:].decode('utf-16le',errors='replace').rstrip('\0') == 'GBVENDOR':
            first,last = struct.unpack_from('<QQ',entry,32)
            if first>=2048 and first<=last and last-first<8388608:
                ranges.append((first*512,(last-first+1)*512))
    if len(ranges)!=1:
        raise ValueError('未找到唯一的 GBVENDOR 分区')
    return ranges[0]


def gpu_build(folder, tool, assets, packages, report, *, bluetooth=False, pastel=False):
    exe=tool.with_name('qemu-system-x86_64.exe')
    dest=folder/'base-virgl.qcow2'
    with tempfile.TemporaryDirectory(dir=folder,prefix='.gpu-') as tmp:
        stage=Path(tmp)
        def img(*args):
            return subprocess.run([tool,*args],cwd=stage,check=True,timeout=300,stdout=subprocess.PIPE).stdout
        img('dd','-f','qcow2','if=../base.qcow2','of=gpt','bs=512','count=34')
        offset,size=gpu_region((stage/'gpt').read_bytes())
        if shutil.disk_usage(folder).free < 2*size+1024**3:
            raise OSError(28,'图形镜像临时空间不足')
        report('正在组装临时图形构建工具')
        markers={'keep-bluetooth':b'1'} if bluetooth else {}
        if pastel:
            markers['keep-pastel']=b'1'
        gpu_ramdisk(stage, assets, packages, blobs=markers)
        img('create','-f','qcow2','-F','qcow2','-b','../base.qcow2','overlay')
        img('create','-f','qcow2','scratch','4G')
        cmd=[exe]
        if (exe.parent/'share').is_dir():
            cmd += ['-L',exe.parent/'share']
        cmd += ['-machine','q35','-accel','tcg','-cpu','max','-m','768','-smp','2',
                '-nodefaults','-nic','none','-display','none','-no-reboot','-serial','file:console',
                '-kernel','kernel','-initrd','init.gz','-append','console=ttyS0 quiet panic=1 rdinit=/init',
                '-blockdev','driver=qcow2,file.driver=file,file.filename=overlay,node-name=layer',
                '-blockdev',f'driver=raw,file=layer,offset={offset},size={size},node-name=vendor',
                '-device','virtio-blk-pci,drive=vendor,serial=gbvendor,addr=03.0',
                '-drive','file=scratch,format=qcow2,if=none,id=work',
                '-device','virtio-blk-pci,drive=work,serial=gbscratch,addr=04.0']
        report('正在构建 Mesa 图形镜像，首次运行需要几分钟')
        try:
            subprocess.run(cmd,cwd=stage,check=True,timeout=2700)
        finally:
            log=(stage/'console').read_bytes()[-4096:] if (stage/'console').exists() else b''
            print(log.decode('utf-8','replace'))
        if pastel and b'GBOS_PASTEL_OK' not in log.splitlines():
            raise RuntimeError('原厂镜像缺少 Pastel 驱动' if b'GBOS_NO_PASTEL' in log.splitlines()
                               else '未确认 Pastel 驱动配置，临时镜像已弃用')
        if b'GBOS_VENDOR_OK' not in log.splitlines():
            raise RuntimeError('构建工具未确认图形镜像有效，临时磁盘已弃用')
        if bluetooth and b'GBOS_BT_VENDOR_PRESERVED' not in log.splitlines():
            raise RuntimeError('未确认蓝牙服务配置保留，未发布镜像')
        report('正在校验 VirGL 差分盘')
        img('check','-f','qcow2','overlay')
        # The overlay will live beside its immutable backing disk.
        img('rebase','-u','-f','qcow2','-F','qcow2','-b','base.qcow2','overlay')
        if dest.exists() or (folder/'userdata-virgl.qcow2').exists():
            raise FileExistsError('已有 VirGL 磁盘，未覆盖')
        (stage/'overlay').rename(dest)
