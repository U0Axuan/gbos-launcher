import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import vmops


class MigrationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'VM'
        self.target = self.root.parent / '新位置' / 'VM'
        self.folder = self.root / 'prepared'
        self.folder.mkdir(parents=True)

    def migrate(self):
        vmops.migration(self.root, self.target, 'qemu-img', lambda *a, **kw: None)

    def test_nested_existing_and_unclean_rejected(self):
        for target in (self.root, self.root/'nested', self.root.parent):
            with self.assertRaises(ValueError):
                vmops.migration(self.root, target, 'qemu-img', print)
        (self.folder/'.unclean').touch()
        with self.assertRaises(ValueError):
            self.migrate()
        self.assertFalse(self.target.exists())

    @patch('vmops.check_disks')
    def test_modified_source_never_published(self, check):
        src = self.folder/'base.qcow2'
        src.write_bytes(b'old')
        def changed(folder,*args):
            if folder!=self.folder:
                src.write_bytes(b'changed')
        check.side_effect=changed
        with self.assertRaisesRegex(ValueError,'变化'):
            self.migrate()
        self.assertFalse(self.target.exists())

    @unittest.skipUnless(shutil.which('qemu-img') and shutil.which('qemu-io'),'requires QEMU utilities')
    def test_migration_with_absolute_backing(self):
        base = self.folder / 'base.qcow2'
        user = self.folder / 'userdata.qcow2'
        def run(*args):
            subprocess.run(args,check=True,capture_output=True)
        run('qemu-img','create','-f','qcow2',base,'16M')
        run('qemu-io','-f','qcow2','-c','write -P 13 0 4k',base)
        run('qemu-img','create','-f','qcow2','-F','qcow2','-b',base,user)
        run('qemu-io','-f','qcow2','-c','write -P 22 4k 4k',user)
        original=hashlib.sha256(user.read_bytes()).digest()
        self.migrate()
        self.assertEqual(original,hashlib.sha256(user.read_bytes()).digest())
        self.root.rename(self.root.parent/'old')
        moved=self.target/'prepared/userdata.qcow2'
        info=json.loads(vmops.disk_op('qemu-img','info','--output=json',moved))
        self.assertEqual(info['backing-filename'],'base.qcow2')
        run('qemu-io','-f','qcow2','-c','read -P 13 0 4k','-c','read -P 22 4k 4k',moved)

    @unittest.skipUnless(shutil.which('qemu-img'),'requires QEMU utilities')
    def test_unclean_disk_read_only_failure(self):
        base=self.folder/'base.qcow2'
        base.write_bytes(b'not a disk')
        marker=self.folder/'.unclean'
        marker.touch()
        with self.assertRaises((ValueError,subprocess.CalledProcessError)):
            vmops.launch_vm(self.root,[],shutil.which('qemu-img'),'task',lambda *a,**kw: None)
        self.assertEqual(base.read_bytes(),b'not a disk')
        self.assertTrue(marker.exists())

    @unittest.skipUnless(shutil.which('qemu-img'),'requires QEMU utilities')
    def test_clean_check_keeps_hash(self):
        base=self.folder/'base.qcow2'
        vmops.disk_op('qemu-img','create','-f','qcow2',base,'4M')
        before=hashlib.sha256(base.read_bytes()).digest()
        vmops.check_disks(self.folder,'qemu-img',True)
        self.assertEqual(before,hashlib.sha256(base.read_bytes()).digest())
