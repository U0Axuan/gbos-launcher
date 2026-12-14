import subprocess
import unittest
from unittest.mock import patch
import manager as m


class WhpxTest(unittest.TestCase):
    @patch('manager.subprocess.run')
    def test_no_hypervisor_before_disk(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, stderr=(
            b'-accel whpx: WHPX: No accelerator found, hr=00000000\n'
            b'-accel whpx: failed to initialize whpx: No space left on device'))
        with self.assertRaises(m.AcceleratorError) as err:
            m.probe_whpx('qemu.exe')
        self.assertEqual(m.failure_code(err.exception), 'whpx')
        self.assertNotIn('-drive', run.call_args.args[0])
        self.assertIn('-S', run.call_args.args[0])

    @patch('manager.subprocess.run')
    def test_other_error(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, stderr=b'No space left on device')
        with self.assertRaisesRegex(RuntimeError, 'QEMU 启动预检失败'):
            m.probe_whpx('qemu.exe')

    @patch('manager.subprocess.run')
    def test_success(self, run):
        run.return_value = subprocess.CompletedProcess([], 0)
        m.probe_whpx('qemu.exe')
        self.assertIn(b'quit', run.call_args.kwargs['input'])
