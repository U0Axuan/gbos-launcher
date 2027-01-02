"""Save guest RAM, terminate QEMU, then recover using a fresh QEMU process."""
import os, tempfile, subprocess, shutil, threading, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vmops as v
share=Path(os.getenv('QEMU_SHARE','/usr/share'))
with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp)
    user=d/'userdata.qcow2'
    tool=shutil.which('qemu-img')
    v.disk_op(tool,'create','-f','qcow2',user,'64M')
    control=d/'session.power'
    command=[shutil.which('qemu-system-x86_64'),'-L',str(share/'qemu'),'-bios',str(share/'seabios/bios-256k.bin'),
             '-accel','tcg','-machine','q35','-display','none','-nodefaults','-nic','none','-m','64',
             '-drive','file='+str(user)+',format=qcow2,if=virtio','-qmp','stdio']
    if os.name=='nt':
        command[1:5]=['-L',str(Path(command[0]).parent/'share')]
    if os.getenv('GBOS_TEST_IOTHREAD'):
        command[command.index('-drive')+1]='if=none,id=os,format=qcow2,file='+str(user)
        command.extend(['-device','virtio-blk-pci,drive=os'])
        assert v.attach_disk_thread(command)
    for loading in (False,True):
        cmd=command.copy()
        state=v.SleepImage(user,tool,cmd,{'RAM':1,'Screen':'1280x720'})
        assert state.loading==loading
        with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0) as proc:
            timer=threading.Timer(25,proc.kill)
            timer.start()
            actions=[]
            def report(label,**t):
                print(label,t.get('Boot'),actions,t['CanPower'])
                if not actions and t['CanPower']:
                    if loading:
                        assert not state.path.exists()
                        actions.append('restored')
                        control.write_text('freeze')
                    else:
                        actions.append('freeze')
                        control.write_text('freeze')
                elif actions==['restored'] and t['Frozen']:
                    v.request(proc,'quit')
                    actions.append('confirmed')
                elif actions==['freeze'] and t['Frozen'] and t['CanSleep']:
                    actions.append('save')
                    control.write_text('hibernate')
            try:
                assert v.monitor(proc,control,d/'serial',report,sleep=state)=='saved'
                assert not loading and state.present()
                import json
                meta=json.loads(state.display_path.read_text())
                assert meta['Screen']=='1280x720' and meta['Key']==state.path.read_text()
                try:
                    v.SleepImage(user,tool,command+['-no-reboot'],{})
                except ValueError:
                    pass
                else:
                    raise AssertionError('incompatible restore allowed')
            except v.UnconfirmedShutdown:
                assert loading and actions==['restored','confirmed']
            finally:
                timer.cancel()
                if proc.poll() is None: proc.kill()
    assert not state.present()
    v.disk_op(tool,'check',user)
    print('save / new process / load / consume passed')
