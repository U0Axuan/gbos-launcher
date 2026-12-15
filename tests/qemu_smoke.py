"""Linux QEMU integration. Run from the repository root with QEMU_SHARE=/usr/share."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import manager as m
import vmops

q = Path(os.environ.get("QEMU_SHARE", "/usr/share")).resolve()

with tempfile.TemporaryDirectory() as tmp:
 d=Path(tmp)
 # Tiny test guest powers off through the emulated PC ACPI register.
 image=d/'test.img'
 image.write_bytes(bytes.fromhex('ba0406b80020eff4ebfd').ljust(510,b'\0')+b'\x55\xaa')
 for mode in ('guest','host'):
  cmd=['qemu-system-x86_64','-L',str(q/'qemu'),'-bios',str(q/'seabios/bios-256k.bin'),'-accel','tcg','-machine','pc','-nodefaults','-display','none','-m','64','-qmp','stdio','-no-reboot']
  if mode=='guest':cmd+=['-drive','file='+str(image)+',format=raw,if=ide']
  else:cmd+=['-S']
  with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0) as proc:
   timer=threading.Timer(7,proc.kill)
   timer.start()
   def report(*args,**kw):
    if mode=='host':vmops.request(proc,'quit')
   try:
    vmops.monitor(proc,d/'power',d/'log',report)
    assert mode=='guest'
    print('guest clean shutdown confirmed',proc.returncode)
   except vmops.UnconfirmedShutdown:
    assert mode=='host' and proc.returncode==0
    print('host QMP quit with exit 0 classified unclean')
   finally:timer.cancel()

with tempfile.TemporaryDirectory() as d:
 root=Path(d)
 runtime=root/('qemu-'+m.QEMU_BUILD)
 (runtime/'share').mkdir(parents=True)
 (runtime/'VERSION').write_text('11.1.94')
 (runtime/'.gbos-source').write_text(m.QEMU_HASH)
 (runtime/'share/bios-256k.bin').touch()
 (runtime/'libglib-2.0-0.dll').touch()
 for n in ['qemu-system-x86_64','qemu-img']:
  (runtime/(n+'.exe')).symlink_to(Path(shutil.which(n)).resolve())
 (root/'prepared').mkdir()
 (root/'prepared/.unclean').touch()
 disk=root/'prepared/userdata.qcow2'
 subprocess.run(['qemu-img','create','-f','qcow2',disk,'16M'],check=True)
 with subprocess.Popen(['qemu-system-x86_64','-L',str(q/'qemu'),'-bios',str(q/'seabios/bios-256k.bin'),'-accel','tcg','-machine','pc','-nodefaults','-display','none','-m','64','-qmp','stdio','-S','-drive',f'file={disk},format=qcow2,if=ide'],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
  try:
   assert b'QMP' in p.stdout.readline()
   try:m.guard_disk(root)
   except m.DiskUnavailable:print('LIVE DISK BLOCK PASS')
   else:raise AssertionError('not blocked')
  finally:p.terminate();p.wait(timeout=5)
 m.guard_disk(root)
 print('RELEASE PASS')

with tempfile.TemporaryDirectory() as d:
 root=Path(d)
 def run(*args):subprocess.run(args,cwd=root,check=True,stdout=subprocess.DEVNULL)
 run('qemu-img','create','-f','qcow2','base.qcow2','32M')
 run('qemu-img','create','-f','qcow2','-F','qcow2','-b','base.qcow2','userdata.qcow2')
 run('qemu-io','-f','qcow2','-c','write -P 0xab 0 4096','userdata.qcow2')
 vmops.check_disks(root,'qemu-img',True)
 run('qemu-io','-f','qcow2','-c','read -P 0xab 0 4096','userdata.qcow2')
 disk=root/'userdata.qcow2'
 disk.write_bytes(disk.read_bytes()[:55])
 before=disk.read_bytes()
 try:vmops.check_disks(root,'qemu-img',True)
 except subprocess.CalledProcessError:pass
 else:raise AssertionError()
 assert before==disk.read_bytes()
 print('QCOW2 PASS')
