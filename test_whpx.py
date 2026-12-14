import subprocess
import unittest
from unittest.mock import patch
import manager as m


class WhpxTest(unittest.TestCase):
    def test_no_hypervisor(self):
        with self.assertRaises(m.AcceleratorError) as err:
            m.check_accelerator_error(
                b'-accel whpx: WHPX: No accelerator found, hr=00000000\n'
                b'-accel whpx: failed to initialize whpx: No space left on device')
        self.assertEqual(m.failure_code(err.exception), 'whpx')

    def test_other_error(self):
        m.check_accelerator_error(b'No space left on device')

    def test_windows_versions_only(self):
        from pathlib import Path
        with patch.object(m, 'find_qemu', return_value=Path('qemu')), patch.object(m, 'os') as win, \
                patch.object(m.subprocess, 'run') as run:
            win.name = 'nt'
            win.pathsep = ';'
            win.environ = {}
            m.ensure_qemu('VM')
            self.assertEqual([call.args[0][1:] for call in run.call_args_list],
                             [['--version'], ['--version']])

    def test_windows_launch_and_fresh_install_without_paused_guest(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            disk = root/'prepared'
            disk.mkdir()
            for name in m.DISKS:
                (disk/name).touch()
            cfg = dict(CPU=4, RAM=4, Screen='auto', China=True, Full=False)
            with patch.object(m,'os') as win, patch.object(m,'install_code'), \
                    patch.object(m,'find_qemu',return_value=root), patch.object(m,'ensure_qemu'), \
                    patch.object(m,'launch_vm') as launch, patch.object(m,'recovery',side_effect=SystemExit) as download, \
                    patch.object(m.subprocess, 'run') as run:
                win.name = 'nt'
                m.run(root,'launch',cfg)
                launch.assert_called_once()
                (disk/'kernel').unlink()
                with self.assertRaises(SystemExit):
                    m.run(root,'launch',cfg)
                download.assert_called_once()
                run.assert_not_called()
