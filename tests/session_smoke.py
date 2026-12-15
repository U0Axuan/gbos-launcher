"""Exercise the actual QMP controller, including a visible VGA console."""
from pathlib import Path
import sys, os, tempfile, threading, subprocess, json, time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vmops as vm
share=Path(os.getenv('QEMU_SHARE','/usr/share')).resolve()
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    control=root/'run.power'
    frame=root/'run.png'
    cmd=['qemu-system-x86_64','-L',str(share/'qemu'),'-bios',str(share/'seabios/bios-256k.bin'),
         '-accel','tcg','-display','none','-nodefaults','-device','VGA,romfile='+str(share/'seabios/vgabios-stdvga.bin'),'-m','128','-nic','none','-qmp','stdio']
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0) as p:
        timer=threading.Timer(40,p.kill)
        timer.start()
        seen=[]
        def report(label,**t):
            if not seen and t.get('CanPower'):
                control.write_text('freeze');seen.append('stop')
            elif seen==['stop'] and t.get('Frozen'):
                control.write_text('thaw');seen.append('resume')
            elif seen==['stop','resume'] and t.get('CanPower'):
                control.write_text('preview');seen.append('preview')
            elif frame.exists() and len(seen)==3:
                assert frame.read_bytes()[:8]==bytes.fromhex('89504e470d0a1a0a')
                seen.append('PNG');control.with_suffix('.viewing').touch()
            elif len(seen)==4 and not t.get('Preview'):
                assert not frame.exists()
                seen.append('auto-stop');vm.request(p,'quit')
        try:
            vm.monitor(p,control,root/'serial',report)
        except vm.UnconfirmedShutdown:
            assert seen==['stop','resume','preview','PNG','auto-stop'], seen
            print(seen)
        finally:
            timer.cancel()
            if p.poll() is None:p.kill()
