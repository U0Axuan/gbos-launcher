"""Reproduce the embedded PID 1 probe with GNU binutils on x86-64."""
import gzip
from pathlib import Path
import subprocess
import tempfile
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import manager

with tempfile.TemporaryDirectory() as tmp:
    obj = Path(tmp)/'avx.o'
    binary = Path(tmp)/'avx'
    subprocess.run(['as','--64',Path(__file__).with_name('linux_avx.S'),'-o',obj],check=True)
    subprocess.run(['ld','-s','-z','noseparate-code','-o',binary,obj],check=True)
    init = binary.read_bytes()

out = bytearray()
def emit(n, path, mode, data=b'', major=0, minor=0):
    name = path.encode()+b'\0'
    fields = (n,mode,0,0,1,0,len(data),0,0,major,minor,len(name),0)
    out.extend(b'070701'+b''.join(b'%08x'%v for v in fields)+name)
    out.extend(bytes(-len(out)%4))
    out.extend(data)
    out.extend(bytes(-len(out)%4))

emit(1,'dev',0o40755)
emit(2,'dev/console',0o20600,b'',5,1)
emit(5,'dev/kmsg',0o20600,b'',1,11)
emit(3,'init',0o100755,init)
emit(4,'TRAILER!!!',0)
if out != gzip.decompress(manager.LINUX_PROBE):
    print(gzip.compress(out,mtime=0).hex())
    raise SystemExit('Probe differs from manager.LINUX_PROBE')
print('Linux AVX probe verified')
