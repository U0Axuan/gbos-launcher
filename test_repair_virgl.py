import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
import repair_virgl as r


@unittest.skipUnless(shutil.which('qemu-img') and shutil.which('qemu-io'),'QEMU utilities')
class Clone(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'VM, test'
        self.target=self.root.parent/'new'
        self.p=self.root/'prepared'
        self.p.mkdir(parents=True)
        (self.root/'.version').write_text(r.manager.PIN)
        raw=self.root.parent/'raw'
        data=bytearray(34*512)
        data[512:520]=b'EFI PART'
        data[1080:1096]='GBVENDOR'.encode('utf-16le')
        struct.pack_into('<QQ',data,1056,2048,4095)
        struct.pack_into('<QIII',data,584,2,128,128,zlib.crc32(data[1024:]))
        raw.write_bytes(data)
        with raw.open('ab') as f:f.truncate(8<<20)
        self.img('convert','-f','raw','-O','qcow2',str(raw),'base.qcow2')
        self.base='base-virgl.qcow2'
        self.user='userdata-virgl.qcow2'
        self.overlay(self.p,self.base,'base.qcow2')
        self.write(self.p/self.base,'1M',1)
        self.overlay(self.p,self.user,self.base)
        self.write(self.p/self.user,'5M',7)

    def img(self,*args):
        subprocess.run(['qemu-img',*args],cwd=self.p,check=True,capture_output=True)

    def overlay(self,p,name,parent):
        subprocess.run(['qemu-img','create','-q','-f','qcow2','-F','qcow2','-b',parent,name],cwd=p,check=True)

    def write(self,path,pos,value):
        subprocess.run(['qemu-io','-f','qcow2','-c',f'write -P {value} {pos} 4k',path],check=True,capture_output=True)

    def build(self,clone,tool):
        p=clone/'prepared'
        self.overlay(p,self.base,'base.qcow2')
        self.write(p/self.base,'1M',2)

    def digest(self):
        return {p.name:hashlib.sha256(p.read_bytes()).digest() for p in self.p.iterdir()}

    def test_clone(self):
        before=self.digest()
        (self.root/'snapshots-virgl').mkdir()
        r.repair(self.root,self.target,'qemu-img',self.build)
        self.assertEqual(before,self.digest())
        self.assertTrue((self.root/'snapshots-virgl').exists())
        self.assertFalse((self.target/'snapshots-virgl').exists())
        for pos,value in [('1M',2),('5M',7)]:
            subprocess.run(['qemu-io','-r','-f','qcow2','-c',f'read -P {value} {pos} 4k',self.target/'prepared'/self.user],check=True,capture_output=True)

    def test_vendor_modified(self):
        self.write(self.p/self.user,'1M',5)
        with self.assertRaises(ValueError):
            r.repair(self.root,self.target,'qemu-img',self.build)
        self.assertFalse(self.target.exists())

    def test_bad_build(self):
        def bad(clone,tool):
            self.build(clone,tool)
            self.write(clone/'prepared'/self.base,'4M',3)
        before=self.digest()
        with self.assertRaises(ValueError):
            r.repair(self.root,self.target,'qemu-img',bad)
        self.assertFalse(self.target.exists())
        self.assertEqual(before,self.digest())

    def test_guard(self):
        for target in (self.root/'nested',self.root.parent):
            with self.assertRaises(ValueError):
                r.repair(self.root,target,'qemu-img',self.build)
        (self.p/'userdata-virgl.sleep').touch()
        with self.assertRaises(ValueError):
            r.repair(self.root,self.target,'qemu-img',self.build)

    def test_partial_megabyte(self):
        r.compare_region('qemu-img',self.p/self.user,self.p/self.base,512,66048)

    def test_interrupted_build(self):
        def stop(clone,tool):
            raise RuntimeError('cancelled')
        before=self.digest()
        with self.assertRaisesRegex(RuntimeError,'cancelled'):
            r.repair(self.root,self.target,'qemu-img',stop)
        self.assertEqual(before,self.digest())
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.root.parent.glob('.gbos-bt-*')))

class ManagedClone(unittest.TestCase):
    def test_modes(self):
        from unittest.mock import patch
        for mode in ('clone-bt','clone-pastel','clone-vulkan'):
            with tempfile.TemporaryDirectory() as tmp, patch.object(r.manager,'find_qemu',return_value=Path(tmp)), patch.object(r.manager,'prepare_gpu') as prepare, patch.object(r,'repair') as clone:
                root=Path(tmp)
                cfg={'Target':str(root/'dest'),'China':True}
                r.manager.run(root,mode,cfg)
                args=clone.call_args.args
                self.assertEqual(args[1],root/'dest')
                args[3](root/'stage',args[2])
                self.assertEqual(prepare.call_args.args[2]['BluetoothID'],mode!='clone-vulkan')
                self.assertEqual(prepare.call_args.kwargs['pastel'],mode!='clone-bt')
                self.assertNotIn('BluetoothID',cfg)

    def test_clone_before_first_launch_after_upgrade(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.object(r.manager,'find_qemu',side_effect=[None,Path(tmp)]), patch.object(r.manager,'ensure_qemu') as ensure, patch.object(r,'repair') as clone:
            root=Path(tmp)
            r.manager.run(root,'clone-bt',{'China':True,'Target':str(root/'dest')})
            ensure.assert_called_once_with(root,True,False)
            self.assertEqual(clone.call_args.args[2],root/'qemu-img.exe')
