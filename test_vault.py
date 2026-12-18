from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import vault


@unittest.skipUnless(shutil.which('qemu-img') and shutil.which('qemu-io'),'needs qemu-utils')
class VaultTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'测试 VM'
        folder=self.root/'prepared'
        folder.mkdir(parents=True)
        self.base=folder/'base.qcow2'
        self.user=folder/'userdata.qcow2'
        self.call('qemu-img','create','-f','qcow2',self.base,'16M')
        self.io(self.base,'write -P 11 0 4k')
        self.call('qemu-img','create','-f','qcow2','-F','qcow2','-b',self.base,self.user)
        self.io(self.user,'write -P 22 4k 4k')

    def call(self,*args):
        subprocess.run(args,capture_output=True,check=True)

    def io(self,disk,command):
        self.call('qemu-io','-f','qcow2','-c',command,disk)

    def op(self,action,**cfg):
        return vault.vault_action(self.root,action,cfg,'qemu-img',lambda *a:None)

    def test_bin(self):
        point = self.op('snapshot')
        trash = self.op('recycle',Point=point.name)
        self.assertFalse(point.exists())
        self.op('undelete',Point=point.name)
        self.op('verify',Point=point.name)
        self.op('recycle',Point=point.name)
        extra = trash/'extra'
        extra.touch()
        with self.assertRaises(ValueError):
            self.op('purge',Point=point.name)
        extra.unlink()
        self.op('purge',Point=point.name)
        self.assertFalse(trash.exists())
        self.io(self.user,'read -P 22 4k 4k')

    def test_restore_and_undo(self):
        point=self.op('snapshot',Label='升级前')
        self.op('verify',Point=point.name)
        self.io(self.user,'write -P 33 4k 4k')
        self.op('restore',Point=point.name)
        self.io(self.user,'read -P 11 0 4k')
        self.io(self.user,'read -P 22 4k 4k')
        other=next(p for p in point.parent.iterdir() if p!=point)
        self.op('restore',Point=other.name)
        self.io(self.user,'read -P 33 4k 4k')

    def test_backup_portable(self):
        point=self.op('backup',Target=str(self.root.parent))
        disk=point/'disk.qcow2'
        self.assertNotIn('backing-filename',vault.image_info('qemu-img',disk))
        self.io(self.user,'write -P 33 4k 4k')
        self.op('import-backup',Target=str(point))
        self.root.rename(self.root.parent/'old')
        for path in (disk,self.root.parent/'old/prepared/userdata.qcow2'):
            self.io(path,'read -P 11 0 4k')
            self.io(path,'read -P 22 4k 4k')

    def test_invalid_backup(self):
        point=self.op('snapshot')
        original=self.user.read_bytes()
        (point/'disk.qcow2').write_bytes(b'bad')
        with self.assertRaises(ValueError):
            self.op('restore',Point=point.name)
        self.assertEqual(self.user.read_bytes(),original)

    def test_reject_foreign_base_and_paths(self):
        point=self.op('snapshot')
        self.io(self.base,'write -P 66 8k 4k')
        for key in [point.name,'../bad']:
            with self.assertRaises(ValueError):
                self.op('restore',Point=key)

    def test_replace_failure(self):
        point=self.op('snapshot')
        self.io(self.user,'write -P 77 4k 4k')
        with patch('vault.os.replace',side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.op('restore',Point=point.name)
        self.io(self.user,'read -P 77 4k 4k')
        self.assertEqual(len(list(point.parent.iterdir())),2)

    def test_snapshot_moves_with_vm(self):
        from vmops import migration
        point=self.op('snapshot')
        target=self.root.parent/'New VM'
        migration(self.root,target,'qemu-img',lambda *a,**kw:None)
        self.root.rename(self.root.parent/'previous')
        self.root=target
        self.user=target/'prepared/userdata.qcow2'
        self.io(self.user,'write -P 41 4k 4k')
        self.op('restore',Point=point.name)
        self.io(self.user,'read -P 22 4k 4k')

    def test_virgl_separate_restore(self):
        gpu=self.base.parent/'base-virgl.qcow2'
        disk=self.base.parent/'userdata-virgl.qcow2'
        for parent, child in [(self.base,gpu),(gpu,disk)]:
            self.call('qemu-img','create','-f','qcow2','-F','qcow2','-b',parent,child)
        self.io(disk,'write -P 33 4k 4k')
        point=self.op('snapshot',SoftwareGPU=False)
        self.assertEqual(point.parent.name,'snapshots-virgl')
        self.io(disk,'write -P 44 4k 4k')
        self.op('restore',SoftwareGPU=False,Point=point.name)
        self.io(disk,'read -P 33 4k 4k')
        self.io(self.user,'read -P 22 4k 4k')
        with self.assertRaises((FileNotFoundError,ValueError)):
            self.op('verify',SoftwareGPU=True,Point=point.name)

    def test_move_virgl_with_snapshot(self):
        import vmops
        folder=self.user.parent
        for parent,child in [('base.qcow2','base-virgl.qcow2'),('base-virgl.qcow2','userdata-virgl.qcow2')]:
            self.call('qemu-img','create','-f','qcow2','-F','qcow2','-b',parent,folder/child)
        self.io(folder/'userdata-virgl.qcow2','write -P 55 8k 4k')
        point=self.op('snapshot',SoftwareGPU=False)
        target=self.root.parent/'moved'
        vmops.migration(self.root,target,'qemu-img',lambda *a,**kw:None)
        self.root.rename(self.root.parent/'old')
        self.root=target
        self.op('verify',SoftwareGPU=False,Point=point.name)
        self.io(target/'prepared/userdata-virgl.qcow2','read -P 55 8k 4k')

    def test_expand_and_compact_copy(self):
        import manager
        manager.maintain_disk(self.root,dict(Target='1'),'qemu-img',True)
        info=json.loads(subprocess.check_output(['qemu-img','info','--output=json',self.user]))
        self.assertEqual(info['virtual-size'],1024**3)
        self.io(self.user,'read -P 22 4k 4k')
        with self.assertRaises(ValueError):
            manager.maintain_disk(self.root,dict(Target='1'),'qemu-img',True)
        manager.maintain_disk(self.root,{},'qemu-img',False)
        self.io(self.user,'read -P 22 4k 4k')
        self.assertEqual(len(list((self.root/'snapshots').glob('*/point.json'))),2)

    def test_fyde_standalone(self):
        disk=self.root/'fyde-system.qcow2'
        self.call('qemu-img','create','-f','qcow2',disk,'32M')
        self.io(disk,'write -P 28 0 4k')
        snap=self.op('snapshot',FydeMode='vault')
        self.assertEqual(snap.parent.name,'fyde-snapshots')
        self.io(disk,'write -P 41 0 4k')
        self.op('restore',FydeMode='vault',Point=snap.name)
        self.io(disk,'read -P 28 0 4k')
        (self.root/'.fyde-unclean').touch()
        with self.assertRaises(ValueError):
            self.op('snapshot',FydeMode='vault')
