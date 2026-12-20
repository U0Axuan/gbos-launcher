"""Use real QMP and a disposable VM, with no Android device attached."""
import os, socket, sys, subprocess, tempfile, threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vmops as v
share=Path(os.getenv('QEMU_SHARE','/usr/share')).resolve()
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    ctl=root/'task.power'
    cmd=['qemu-system-x86_64','-L',str(share/'qemu'),'-bios',str(share/'seabios/bios-256k.bin'),
         '-accel','tcg','-nodefaults','-display','none','-m','128','-netdev','user,id=net0',
         '-device','virtio-net-pci,netdev=net0,romfile=','-device','qemu-xhci','-device','usb-tablet,id=gbCameraID','-qmp','stdio']
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0) as p:
        stop=threading.Event()
        live=v.LiveADB(None,lambda:'/bin/false',stop,root/'task',p.pid,False)
        timer=threading.Timer(22,p.kill)
        timer.start()
        seen=[]
        def report(label,**t):
            print(label,t['ADBStatus'],t['PowerNote'])
            if not seen and t['CanRepair'] and '已挂接客体' in t['USBStatus'] and '列表核实' not in t['USBStatus']:
                ctl.write_text('adb-repair')
                seen.append('repair')
            elif seen==['repair'] and t['ADBDirect']:
                ip,port=t['ADBAddress'].split(':')
                assert ip=='127.0.0.1'
                with socket.create_connection((ip,int(port)),timeout=2):pass
                seen.append('forward')
                ctl.write_text('shutdown')
            elif len(seen)==2 and '电源按键' in t['PowerNote']:
                seen.append('fallback')
                v.request(p,'quit')
        try:
            v.monitor(p,ctl,root/'serial',report,live=live,usb=v.USBStatus({'CameraID':'17ef:482f'}))
        except v.UnconfirmedShutdown:
            assert seen==['repair','forward','fallback'],seen
            print('Live port and power fallback PASS')
        finally:
            stop.set()
            timer.cancel()
            if p.poll() is None:p.kill()
