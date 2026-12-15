"""Exercise the shipped networkless maintenance VM against disposable copies."""
from pathlib import Path
import os, tempfile, sys, shutil, subprocess
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_capacity import layout
from manager import grow_android

def call(*args):
    subprocess.run(args,check=True)

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    tool=root/'qemu-img.exe'
    tool.symlink_to(shutil.which('qemu-img'))
    (root/'qemu-system-x86_64.exe').symlink_to(shutil.which('qemu-system-x86_64'))
    for fs in ['ext4','f2fs']:
        h,t,n=layout(1)
        raw=root/'raw'
        data=root/'data'
        image=root/'test.qcow2'
        with data.open('wb') as f:
            f.truncate(1024**3)
        call('mkfs.'+fs,'-F' if fs=='ext4' else '-f',data)
        if fs=='ext4':
            call('debugfs','-w','-R','write /etc/hostname /sentinel',data)
        with raw.open('wb') as out,data.open('rb') as src:
            out.write(h)
            out.seek(2048*512)
            shutil.copyfileobj(src,out)
            out.write(t)
        call(tool,'convert','-O','qcow2',raw,image)
        grow_android(root,{'Target':2},tool,image,n*512)
        call(tool,'check',image)
        if fs=='ext4':
            call(tool,'dd','if='+str(image),'of='+str(data),'bs=1M','skip=1','count=2049')
            call('debugfs','-R','dump /sentinel '+str(root/'out'),data)
            assert (root/'out').read_bytes()==Path('/etc/hostname').read_bytes()
        print(fs,'growth passed')
