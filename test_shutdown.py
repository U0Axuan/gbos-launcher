import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import vmops


class FinishedProcess:
    def __init__(self, reason, code=0):
        self.returncode = code
        message = {'event':'SHUTDOWN','data':{'guest':reason.startswith('guest-'),'reason':reason}}
        self.stdout = io.BytesIO((json.dumps(message)+'\n').encode() if reason else b'')

    def poll(self):
        return self.returncode

    def __enter__(self):
        return self

    def __exit__(self,*args):
        pass


class ShutdownTests(unittest.TestCase):
    def test_exit_status_alone_does_not_mean_clean(self):
        for reason in ('', 'host-qmp-quit', 'host-ui', 'guest-reset', 'guest-panic'):
            with self.subTest(reason=reason), self.assertRaises(vmops.UnconfirmedShutdown):
                vmops.monitor(FinishedProcess(reason),None,None,print)
        with self.assertRaises(RuntimeError):
            vmops.monitor(FinishedProcess('guest-shutdown',1),None,None,print)
        self.assertFalse(vmops.monitor(FinishedProcess('guest-shutdown'),None,None,print))

    def test_dirty_flag_survives_and_next_launch_checks_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/'prepared'
            folder.mkdir()
            disk=folder/'userdata.qcow2'
            disk.write_bytes(b'keep user disk')
            marker=folder/'.unclean'
            plan=json.dumps(dict(command=['qemu-system-x86_64.exe','-serial','none'],disk=str(disk)))
            def launch():
                vmops.launch_vm(root,[],None,str(root/'task'),lambda *a,**kw:None)
            with patch('vmops.SleepImage',return_value=None), patch('vmops.check_disks') as check, patch('subprocess.run') as dry, patch('subprocess.Popen') as popen:
                dry.return_value.stdout=plan
                popen.return_value=FinishedProcess('host-ui')
                with self.assertRaises(vmops.UnconfirmedShutdown):
                    launch()
                self.assertTrue(marker.exists())
                check.side_effect=ValueError('check failed')
                with self.assertRaisesRegex(ValueError,'check failed'):
                    launch()
                check.assert_called_with(folder,None,True)
                self.assertEqual(popen.call_count,1)
                self.assertEqual(popen.call_args.kwargs["bufsize"],0)
                self.assertTrue(marker.exists())
                check.side_effect=None
                popen.return_value=FinishedProcess('guest-shutdown')
                launch()
                self.assertFalse(marker.exists())
                self.assertEqual(disk.read_bytes(),b'keep user disk')

class PanicTest(unittest.TestCase):
    def test_init_avx(self):
        msg = b'init[1] trap invalid opcode\nKernel panic - not syncing: Attempted to kill init!\nCode: <c5> f8 57 c0'
        self.assertIn('AVX',vmops.panic_reason(msg))
        self.assertNotIn('AVX',vmops.panic_reason(msg.replace(b'<c5>',b'<ff>')))
        self.assertFalse(vmops.panic_reason(b'Code: <c5> f8 57 c0'))

class ControlPipeTests(unittest.TestCase):
    def test_windows_invalid_argument_preserves_unclean(self):
        from unittest.mock import Mock
        proc = Mock()
        proc.stdout = io.BytesIO(b'{"QMP":{}}\n{"QMP":{}}\n')
        proc.stdin.write.side_effect = OSError(22, 'Invalid argument')
        proc.poll.side_effect = [None, None, None, 0]
        proc.returncode = 0
        with self.assertRaises(vmops.UnconfirmedShutdown):
            vmops.monitor(proc, None, None, print)
        self.assertEqual(proc.stdin.write.call_count, 1)

    def test_short_write(self):
        from unittest.mock import Mock
        proc = Mock()
        data = bytearray()
        def write(b):
            data.extend(b[:3])
            return len(b[:3])
        proc.stdin.write.side_effect = write
        vmops.request(proc, 'system_powerdown')
        self.assertEqual(json.loads(data)['execute'], 'system_powerdown')
