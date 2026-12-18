"""Exercise both FydeOS device plans using only disposable disks."""
import sys,tempfile,subprocess,time,json,threading,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import manager as m, vmops
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    m.ensure_qemu(root,False)
    runtime=m.find_qemu(root)
    tool=runtime/'qemu-img.exe'
    try:
        image=m.fyde_image(root,'official:iris')
    except m.DownloadError as err:
        print('Official fetch failed; test only the QEMU topology',err)
        image=root/'fixture.bin'
        image.write_bytes(bytes(512)+b'EFI PART'+bytes(1048576-520))

    print('Image size',Path(image).stat().st_size)
    disk=m.fyde_disk(root,tool,'install',64)
    for mode in ('disk','install'):
        cfg=dict(FydeMode=mode,Target=image,CPU=2,RAM=4,Offline=True,TCG=True)
        cmd=m.fyde_command(runtime,cfg,disk)
        cmd[cmd.index('-display')+1]='none'
        with subprocess.Popen(cmd,cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0) as p:
            timer=threading.Timer(290,p.kill)
            timer.start()
            try:
                assert 'QMP' in json.loads(p.stdout.readline())
                def send(name,args=None):
                    vmops.request(p,name,args)
                    for line in p.stdout:
                        msg=json.loads(line)
                        if "event" in msg: print(msg)
                        if msg.get('id')==name:
                            assert 'return' in msg,msg
                            return msg['return']
                    raise RuntimeError('no QMP response')
                send('qmp_capabilities')
                devices=[x['device'] for x in send('query-block')]
                print(mode,devices)
                assert 'system' in devices and ('live' in devices)==(mode=='install')
                if mode=='install' and Path(image).stat().st_size>1048576:
                    for i in [15,45,60,80]:
                        time.sleep(i)
                        if p.poll() is not None: raise RuntimeError('Early exit', p.returncode, p.stdout.read()[-1024:])
                        send('screendump',dict(filename=str(Path.cwd()/('screen%d.png'%i)),format='png'))
                        print((root/'serial.log').read_bytes()[-650:])
                send('quit')
                assert p.wait(12)==0
            finally:
                timer.cancel()
                if p.poll() is None:p.kill()
    vmops.disk_op(tool,'check',disk)

    assert Path(image).name!='fixture.bin','Only topology checked'
