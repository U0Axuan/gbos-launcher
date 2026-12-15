import hashlib
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import manager as m


class DiskInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/'GBOS 测试 VM'
        for folder in ['assets','scripts','launcher','patches/color_fix','downloads']:
            (self.root/folder).mkdir(parents=True)
        self.archive = self.root/'downloads/ruby-recovery.zip'
        with zipfile.ZipFile(self.archive, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('nested/android-desktop-recovery.bin', b'Q'*1048576)
        self.sha = m.digest(self.archive)
        self.dest = self.root/'prepared'

    def test_cached_install_without_powershell(self):
        def build(args, **kw):
            self.assertEqual(args[0], m.sys.executable)
            self.assertTrue(args[5].name.endswith('.py'))
            root = kw['cwd']
            self.assertEqual((root/'downloads/ruby-recovery.raw').stat().st_size,1048576)
            folder=root/'prepared'
            for name in m.DISKS:
                (folder/name).write_bytes(b'x')
            assets={k:dict(file=n,sha256=hashlib.sha256(b'x').hexdigest()) for k,n in [
                ('kernel','kernel'),('initrd','initrd.gz'),('cmdline','cmdline.txt'),('disk','base.qcow2')]}
            (folder/'vm.json').write_text(json.dumps(dict(assets=assets)))

        def execute(args, **kw):
            if args[0]==m.sys.executable:
                build(args, **kw)
            else:
                self.assertEqual(args[0].name,'qemu-img.exe')
            return subprocess.CompletedProcess(args,0,b'{"virtual-size":36984340992}')

        with patch.object(m,'DIGEST',self.sha), patch.object(m,'install_code'), \
                patch.object(m,'ensure_qemu'), patch.object(m,'find_qemu',return_value=self.root), \
                patch.object(m,'verify_data_image') as verify, patch.object(subprocess,'run',side_effect=execute) as run, patch('urllib.request.urlopen') as get:
            m.run(self.root,'install',{'China':True,'Mirror':''})
            get.assert_not_called()
            self.assertEqual(run.call_count,4)
            verify.assert_called_once()
        self.assertTrue((self.dest/'base.qcow2').is_file())
        self.assertEqual(m.digest(self.archive),self.sha)

    def test_partial_disk_preserved(self):
        self.dest.mkdir()
        user=self.dest/'userdata.qcow2'
        user.write_bytes(b'user data')
        with self.assertRaises(FileExistsError):
            m.assemble_disk(self.root,self.archive,'tool')
        self.assertEqual(user.read_bytes(),b'user data')

    def test_reject_ambiguous_archive(self):
        with zipfile.ZipFile(self.archive,'a') as z:
            z.writestr('other-android-desktop.bin',b'bad')
        with self.assertRaises(ValueError):
            m.assemble_disk(self.root,self.archive,'tool')
        self.assertFalse(self.dest.exists())

    def test_patch_failure_is_retryable(self):
        with patch.object(subprocess,'run',side_effect=[None,subprocess.CalledProcessError(1,'patch')]):
            with self.assertRaises(subprocess.CalledProcessError):
                m.assemble_disk(self.root,self.archive,'tool')
        self.assertFalse(self.dest.exists())
        self.assertFalse(list(self.root.glob('.assemble-*')))
        self.assertEqual(m.digest(self.archive),self.sha)
