"""Exercise the launcher's dedicated IOThread on a disposable QCOW2 disk."""
import json,os,shutil,subprocess,sys,tempfile,threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vmops as v

with tempfile.TemporaryDirectory() as tmp:
    disk=Path(tmp)/'test.qcow2'
    tool=shutil.which('qemu-img')
    v.disk_op(tool,'create','-f','qcow2',disk,'64M')
    share=Path(os.getenv('QEMU_SHARE','/usr/share'))
    cmd=[shutil.which('qemu-system-x86_64'),'-L',str(share/'qemu'),'-bios',str(share/'seabios/bios-256k.bin'),
         '-accel','tcg','-machine','q35','-display','none','-nodefaults','-m','64','-S',
         '-drive','if=none,id=os,format=qcow2,file='+str(disk),'-device','virtio-blk-pci,drive=os','-qmp','stdio']
    assert v.attach_disk_thread(cmd)
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0) as p:
        timer=threading.Timer(20,p.kill)
        timer.start()
        def call(name,args=None):
            v.request(p,name,args)
            for line in p.stdout:
                reply=json.loads(line)
                if reply.get('id')==name:
                    assert 'return' in reply,reply
                    return reply['return']
            raise AssertionError(name)
        try:
            call('qmp_capabilities')
            assert any(t['id']=='gbos_io' for t in call('query-iothreads'))
            for op in ('write -q -P 0x5a 0 4M','read -q -P 0x5a 0 4M'):
                result=call('human-monitor-command',{'command-line':'qemu-io os "'+op+'"'})
                assert 'failed' not in result.lower(),result
            call('quit')
            assert p.wait(timeout=4)==0
        finally:
            timer.cancel()
            if p.poll() is None:p.kill()
    v.disk_op(tool,'check',disk)
    subprocess.run(['qemu-io','-f','qcow2','-c','read -q -P 0x5a 0 4M',disk],check=True)
    print('dedicated thread / write / reopen / verify passed')
