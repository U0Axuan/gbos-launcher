import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import manager as m
from test_manager import Response


class QemuTransferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / 'qemu-20260811.exe'
        self.part = self.target.with_suffix('.part')
        self.data = b'MZ' + bytes(range(251))*3820
        cfg = patch.multiple(m, QEMU_HASH=hashlib.sha256(self.data).hexdigest(),
                             QEMU_SIZE=len(self.data), QEMU_CHUNK=131072,
                             phase='qemu', task_file=str(self.target.parent/'task'))
        cfg.start()
        self.addCleanup(cfg.stop)

    def reply(self, req, **kwargs):
        self.assertEqual(req.full_url, m.QEMU_URL)
        if 'Range' not in req.headers:
            return Response(self.data)
        a, b = req.headers['Range'][6:].split('-')
        return Response(self.data,int(a),int(b) if b else len(self.data)-1)

    @patch('urllib.request.urlopen')
    def test_resume_legacy_prefix(self, get):
        self.part.write_bytes(self.data[:333])
        get.side_effect = self.reply
        m.download_qemu(self.target, True)
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertFalse(self.part.exists())
        self.assertTrue(all(int(c.args[0].headers['Range'][6:].split('-')[0])>=333 for c in get.call_args_list))

    @patch('urllib.request.urlopen')
    def test_unsupported_ranges_fall_back(self,get):
        self.part.write_bytes(self.data[:333])
        get.side_effect = lambda *a,**kw: Response(self.data)
        m.download_qemu(self.target,True)
        self.assertEqual(self.target.read_bytes(),self.data)
        self.assertEqual(get.call_args.args[0].headers['Range'],'bytes=333-')

    @patch('urllib.request.urlopen')
    def test_cancel_and_resume(self,get):
        get.side_effect = self.reply
        control = Path(m.task_file+'.control')
        original = m.checkpoint
        def cancel(source,done,total,speed=0):
            if done:
                control.write_text('cancel')
            original(source,done,total,speed)
        with patch.object(m,'checkpoint',cancel), self.assertRaises(SystemExit) as exc:
            m.download_qemu(self.target,True)
        self.assertEqual(exc.exception.code,20)
        self.assertFalse(self.target.exists())
        prefix=self.part.read_bytes()
        self.assertTrue(self.data.startswith(prefix))
        control.unlink()
        m.download_qemu(self.target,True)
        self.assertEqual(self.target.read_bytes(),self.data)

    @patch('urllib.request.urlopen')
    def test_parallel_cache_is_verified_offline(self,get):
        self.part.write_bytes(self.data)
        m.download_qemu(self.target,True)
        m.download_qemu(self.target,True)
        get.assert_not_called()
        self.assertEqual(self.target.read_bytes(),self.data)

    @patch('urllib.request.urlopen')
    def test_checksum_failure_never_commits(self,get):
        self.data = b'X'+self.data[1:]
        get.side_effect=self.reply
        with self.assertRaises(m.DownloadError):
            m.download_qemu(self.target,True)
        self.assertFalse(self.target.exists())

    @patch('urllib.request.urlopen')
    def test_disabled_uses_single_request(self,get):
        get.side_effect = self.reply
        m.download_qemu(self.target,False)
        self.assertEqual(get.call_count,1)
        self.assertNotIn('Range',get.call_args.args[0].headers)

    @patch('urllib.request.urlopen')
    def test_wrong_offset_does_not_overwrite_prefix(self,get):
        self.part.write_bytes(self.data[:321])
        get.side_effect=lambda *a,**kw: Response(self.data,1,3)
        with self.assertRaises(ValueError):
            m.parallel_qemu(self.target)
        self.assertEqual(self.part.read_bytes(),self.data[:321])
