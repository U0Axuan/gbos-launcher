"""Exercise the shipped networkless maintenance VM against disposable copies."""
from pathlib import Path
import os, tempfile, sys, shutil, subprocess
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_capacity import layout
from manager import maintain_disk, vault_action, report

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
        folder=root/'prepared'
        folder.mkdir(exist_ok=True)
        image=folder/'userdata.qcow2'
        base=folder/'base.qcow2'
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
        call(tool,'convert','-O','qcow2',raw,base)
        call(tool,'create','-f','qcow2','-F','qcow2','-b',base.name,image)
        maintain_disk(root,{'Target':'2','SoftwareGPU':True},tool,'grow')
        call(tool,'check',image)
        if fs=='ext4':
            call(tool,'dd','if='+str(image),'of='+str(data),'bs=1M','skip=1','count=2049')
            call('debugfs','-R','dump /sentinel '+str(root/'out'),data)
            assert (root/'out').read_bytes()==Path('/etc/hostname').read_bytes()
        point=next((root/'snapshots').iterdir())
        vault_action(root,'restore',{'Point':point.name,'SoftwareGPU':True},tool,report)
        call(tool,'compare',image,base)
        shutil.rmtree(root/'snapshots')
        image.unlink()
        print(fs,'growth and rollback passed')
