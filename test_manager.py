import io
import tempfile
import hashlib
import unittest
from unittest.mock import patch
from pathlib import Path
import manager as m


class Response(io.BytesIO):
    def __init__(self, data, offset=0, end=None):
        self.status = 206 if end is not None else 200
        self.headers = {'Content-Range': f'bytes {offset}-{end}/{len(data)}'}
        super().__init__(data[offset:end+1] if end is not None else data)

    def geturl(self):
        return 'https://example.org/file'


class ManagerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'recovery.zip'

    @patch('urllib.request.urlopen')
    def test_fallback(self, get):
        get.side_effect = [Response(b'bad'), Response(b'good')]
        m.download(self.path, [('mirror','https://a'), ('official','https://b')],
                   hashlib.sha256(b'good').hexdigest())
        self.assertEqual(self.path.read_bytes(), b'good')

    @patch('urllib.request.urlopen')
    def test_ranges(self, get):
        data = bytes(range(251))*73000
        def reply(req, **kw):
            a,b = map(int,req.headers['Range'][6:].split('-'))
            return Response(data,a,b)
        get.side_effect = reply
        self.path.with_suffix('.part').write_bytes(data[:333])
        with patch.object(m,'DIGEST',hashlib.sha256(data).hexdigest()):
            m.accelerated(self.path)
        self.assertEqual(self.path.read_bytes(),data)

    @patch('subprocess.run')
    @patch('manager.install_code')
    @patch('manager.ensure_qemu')
    def test_launch(self, qemu, install, run):
        disk = self.root / 'prepared'
        disk.mkdir()
        for name in m.DISKS:
            (disk / name).touch()
        m.run(self.root,'launch',dict(CPU=4,RAM=6,Screen='1280x800',China=True,Full=True))
        self.assertEqual(run.call_args.args[0][-7:],['--cpus','4','--memory-mb','6144','--resolution','1280x800','--fullscreen'])

    @patch('urllib.request.urlopen')
    @patch('manager.download')
    def test_rollback(self, download, get):
        import zipfile
        get.return_value = io.BytesIO(b'{"sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}')
        def archive(path,*args):
            with zipfile.ZipFile(path,'w') as z:
                for name in m.CORE:
                    z.writestr('gbos-win-whpx-'+'a'*40+'/'+name,'new')
        download.side_effect = archive
        (self.root/'install.ps1').write_text('old')
        (self.root/'prepared').mkdir()
        disk = self.root/'prepared/userdata.qcow2'
        disk.write_text('data')
        with patch.object(Path,'replace',side_effect=OSError):
            with self.assertRaises(OSError):
                m.install_code(self.root,True,True)
        self.assertEqual((self.root/'install.ps1').read_text(),'old')
        self.assertEqual(disk.read_text(),'data')
        self.assertFalse((self.root/'launcher').exists())

    @patch('urllib.request.urlopen')
    def test_pause_cancel_and_resume_cache(self, get):
        import threading
        import time
        import json
        log = str(self.root / 'job')
        control = Path(log+'.control')
        progress = Path(log+'.json')
        data = b'a' * (3 * 1048576)
        checksum = hashlib.sha256(data).hexdigest()
        def response(req, **kw):
            if 'Range' in req.headers:
                self.assertEqual(req.headers['Range'],'bytes=1048576-')
                return Response(data,1048576,len(data)-1)
            control.write_text('pause')
            return Response(data)
        get.side_effect = response
        sources = [('test','https://example.org/file')]
        result = []
        def worker():
            try:
                m.download(self.path,sources,checksum)
            except SystemExit as err:
                result.append(err.code)
        with patch.object(m,'task_file',log):
            job = threading.Thread(target=worker,daemon=True)
            job.start()
            for _ in range(100):
                if progress.exists() and json.loads(progress.read_text())['Paused']:
                    break
                time.sleep(.02)
            self.assertTrue(json.loads(progress.read_text())['Paused'])
            control.write_text('cancel')
            job.join(3)
            self.assertEqual(result,[20])
            self.assertEqual(self.path.with_suffix('.part').stat().st_size,1048576)
            control.unlink()
            m.download(self.path,sources,checksum)
            self.assertEqual(self.path.read_bytes(),data)

    @patch('manager.install_code')
    @patch('manager.recovery')
    @patch('manager.find_qemu',return_value=None)
    @patch('shutil.which',return_value=None)
    def test_dependency_before_recovery(self, which, find, recovery, install):
        with self.assertRaisesRegex(RuntimeError,'winget'):
            m.run(self.root, 'install', {'China':True})
        recovery.assert_not_called()

    @patch('subprocess.run')
    @patch.dict('os.environ')
    def test_local_qemu(self, run):
        folder = self.root / 'qemu'
        folder.mkdir()
        for name in ['qemu-img.exe','qemu-system-x86_64.exe']:
            (folder/name).touch()
        m.ensure_qemu(self.root)
        self.assertEqual(run.call_count,2)
        self.assertEqual(run.call_args.args[0][1],'--version')
