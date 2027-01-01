from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import manager as m
import io, zipfile


class UpdatePreflight(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root/'prepared'
        self.folder.mkdir()
        for suffix in ('', '-virgl'):
            (self.folder/('userdata'+suffix+'.qcow2')).touch()
        for name in ('ensure_qemu','find_qemu','vault_action','swap_components','guard_disk','recover_components'):
            mock = patch.object(m, name).start()
            setattr(self, name, mock)
        self.addCleanup(patch.stopall)
        self.find_qemu.return_value = self.root
        def archive(path,*args):
            with zipfile.ZipFile(path,'w') as z:
                for name in m.CORE:
                    z.writestr('gbos-win-whpx-'+'a'*40+'/'+name,'ok')
        self.download = patch.object(m,'download',side_effect=archive).start()
        patch.object(m.urllib.request,'urlopen',side_effect=lambda *a,**k: io.BytesIO(
            b'{"sha":"'+b'a'*40+b'"}')).start()

    def update(self):
        m.run(self.root, 'update', {'China':True})

    def test_second_dirty_blocks_both_before_snapshot(self):
        flag = self.folder/'.unclean-virgl'
        flag.touch()
        with self.assertRaisesRegex(m.UnconfirmedShutdown, 'VirGL') as err:
            self.update()
        self.assertEqual(m.failure_code(err.exception), 'unclean')
        self.assertTrue(flag.exists())
        self.vault_action.assert_not_called()
        self.swap_components.assert_not_called()

    def test_both_dirty_named(self):
        for name in ('.unclean','.unclean-virgl'):
            (self.folder/name).touch()
        with self.assertRaisesRegex(m.UnconfirmedShutdown, '标准.*VirGL'):
            self.update()

    def test_clean_checks_once(self):
        self.update()
        self.ensure_qemu.assert_called_once()
        self.assertEqual([call.args[2]['SoftwareGPU'] for call in self.vault_action.call_args_list], [True,False])
        self.swap_components.assert_called_once()

    def test_empty_still_prepares_runtime(self):
        for disk in self.folder.glob('*.qcow2'):
            disk.unlink()
        self.update()
        self.ensure_qemu.assert_called_once()
        self.vault_action.assert_not_called()

    def test_failed_snapshot_blocks_install(self):
        self.vault_action.side_effect = OSError('disk full')
        with self.assertRaises(OSError):
            self.update()
        self.swap_components.assert_not_called()

    def test_current_skips_both_snapshots(self):
        (self.root/'.version').write_text('a'*40)
        for name in m.CORE:
            path=self.root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.touch()
        self.update()
        self.download.assert_not_called()
        self.vault_action.assert_not_called()
        self.swap_components.assert_not_called()

    def test_download_failure_skips_snapshots(self):
        self.download.side_effect=OSError('interrupted')
        with self.assertRaises(OSError):
            self.update()
        self.vault_action.assert_not_called()
        self.swap_components.assert_not_called()

    def test_changed_disk_set_aborts_before_swap(self):
        save=self.download.side_effect
        def changed(*args):
            save(*args)
            (self.folder/'userdata-virgl.qcow2').unlink()
        self.download.side_effect=changed
        with self.assertRaisesRegex(ValueError,'列表'):
            self.update()
        self.vault_action.assert_not_called()
        self.swap_components.assert_not_called()
