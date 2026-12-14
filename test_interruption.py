import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import manager as m


def interrupt(root, point):
    src = root.parent/'src'
    rename, replace = Path.rename, Path.replace

    def move(path, target):
        result = rename(path, target)
        if (point == 'saved' and target == root/m.PENDING/'launcher' or
                point == 'added' and target == root/'scripts' or
                point == 'recover' and target == root/'launcher'):
            os._exit(42)
        return result

    def stamp(path, target):
        replace(path, target)
        os._exit(42)

    with patch.object(Path, 'rename', move), patch.object(Path, 'replace', stamp):
        if point == 'recover':
            m.recover_components(root)
        else:
            m.swap_components(root, src, 'new')


class InterruptionTest(unittest.TestCase):
    def test_process_exit(self):
        for point in ('saved', 'added', 'stamp'):
            with self.subTest(point=point), tempfile.TemporaryDirectory() as d:
                root, src = Path(d)/'VM', Path(d)/'src'
                for folder in (root, src):
                    (folder/'launcher').mkdir(parents=True)
                    (folder/'launcher/code').write_text(folder.name)
                (src/'scripts').mkdir()
                (root/'.version').write_text('old')
                (root/'prepared').mkdir()
                disk = root/'prepared/userdata.qcow2'
                disk.write_bytes(b'original')
                for stage in (point, 'recover'):
                    proc = subprocess.run([sys.executable, '-B', __file__, str(root), stage], timeout=10)
                    self.assertEqual(proc.returncode, 42)
                m.recover_components(root)
                m.recover_components(root)
                self.assertEqual((root/'launcher/code').read_text(), 'VM')
                self.assertEqual((root/'.version').read_text(), 'old')
                self.assertFalse((root/'scripts').exists())
                self.assertFalse((root/m.PENDING).exists())
                self.assertEqual(disk.read_bytes(), b'original')

    def test_commit(self):
        with tempfile.TemporaryDirectory() as d:
            root, src = Path(d)/'VM', Path(d)/'src'
            for folder in (root, src):
                folder.mkdir()
                (folder/'install.ps1').write_text(folder.name)
            m.swap_components(root, src, 'new')
            m.recover_components(root)
            self.assertEqual((root/'install.ps1').read_text(), 'src')
            self.assertEqual((root/'.version').read_text(), 'new')
            self.assertEqual(next(Path(d).glob('backup-*/install.ps1')).read_text(), 'VM')

    def test_disk_timeout_stops_update(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/'prepared').mkdir()
            for name in ('.unclean','userdata.qcow2'):
                (root/'prepared'/name).touch()
            with patch.object(m,'find_qemu',return_value=root), patch.object(m,'install_code') as install, \
                    patch.object(subprocess,'run',side_effect=subprocess.TimeoutExpired('info',30)):
                with self.assertRaises(m.DiskUnavailable) as caught:
                    m.run(root,'update',{'China':True})
                self.assertEqual(m.failure_code(caught.exception),'diskbusy')
                install.assert_not_called()


if __name__ == '__main__' and len(sys.argv) == 3:
    interrupt(Path(sys.argv[1]), sys.argv[2])
