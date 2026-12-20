import os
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
    def test_auto_select_recovery(self):
        def response(req, timeout):
            prefix = bytes.fromhex('504b0304') if 'good' in req.full_url else b'HTML'
            return Response(prefix+bytes(262140),end=262143)
        with patch('urllib.request.urlopen',side_effect=response):
            self.assertEqual(m.fastest_recovery({'a':'https://bad','b':'https://good'}),'b')
            self.assertIsNone(m.fastest_recovery({'a':'https://bad'}))
        with patch('manager.fastest_recovery',return_value='Google 恢复包 · CDN') as race, patch('manager.accelerated') as fast:
            m.recovery(self.path,dict(China=True,Mirror=''))
            self.assertIn('redirector.gvt1.com',fast.call_args.args[1])
            m.recovery(self.path,dict(China=True,Mirror='',RecoveryRoute='Google 恢复包 · 备用'))
            self.assertIn('dl-ssl.google.com',fast.call_args.args[1])
            race.assert_called_once()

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
    @patch('manager.launch_vm')
    @patch('manager.find_qemu',return_value=Path('qemu'))
    def test_launch(self, find, launch, qemu, install, run):
        disk = self.root / 'prepared'
        disk.mkdir()
        for name in m.DISKS:
            (disk / name).touch()
        m.run(self.root,'launch',dict(CPU=4,RAM=6,Screen='1280x800',China=True,Full=True))
        self.assertEqual(launch.call_args.args[1][-7:],['--cpus','4','--memory-mb','6144','--resolution','1280x800','--fullscreen'])
        self.assertNotIn("--accel", launch.call_args.args[1])
        m.run(self.root,"launch",dict(CPU=2,RAM=4,Screen="auto",China=True,Full=False,TCG=True))
        self.assertEqual(launch.call_args.args[1][-4:],["--accel","tcg","--cpu","max"])
        m.run(self.root,"launch",dict(CPU=2,RAM=4,Screen="960x540",China=True,Full=False,TCG=True,NoAudio=True))
        self.assertIn("--no-audio",launch.call_args.args[1])
        self.assertIn("960x540",launch.call_args.args[1])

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
    @patch('manager.portable_qemu', side_effect=RuntimeError('offline'))
    def test_dependency_before_recovery(self, portable, which, find, recovery, install):
        with self.assertRaisesRegex(RuntimeError,'offline'):
            m.run(self.root, 'install', {'China':True})
        recovery.assert_not_called()

    @patch('subprocess.run')
    @patch.dict('os.environ')
    def test_local_qemu(self, run):
        folder = self.root / 'qemu-20261218'
        folder.mkdir()
        (folder/'share').mkdir()
        (folder/'.gbos-source').write_text(m.QEMU_HASH)
        for name in ['qemu-img.exe','qemu-system-x86_64.exe','VERSION','libglib-2.0-0.dll','share/bios-256k.bin']:
            (folder/name).touch()
        (folder/"VERSION").write_text("11.2.0")
        m.ensure_qemu(self.root)
        self.assertEqual(run.call_count,2)
        self.assertEqual(run.call_args.args[0][1],'--version')

    def test_portable_bundle(self):
        folder = os.environ.get('GBOS_TEST_BUNDLE')
        if folder:
            m.validate_bundle(Path(folder))
        with self.assertRaises(ValueError):
            m.validate_bundle(self.root)

    @patch('manager.download_qemu')
    @patch('manager.download')
    @patch('subprocess.run')
    def test_portable_install(self, run, download, qemu):
        def extract(args, **opts):
            if '7z.exe' == args[0].name:
                target = Path(next(v[2:] for v in args if str(v).startswith('-o')))
                (target/'share').mkdir(parents=True)
                for name in ('qemu-system-x86_64.exe','qemu-img.exe','SDL2.dll',
                             'libglib-2.0-0.dll','share/bios-256k.bin','qemu-system-arm.exe'):
                    (target/name).touch()
                (target/'VERSION').write_text('11.2.0')
        run.side_effect = extract
        dest = m.portable_qemu(self.root,True)
        self.assertEqual(dest,self.root/'qemu-20261218')
        self.assertFalse((dest/'qemu-system-arm.exe').exists())
        self.assertEqual(download.call_count,2)
        qemu.assert_called_once_with(self.root/'downloads/qemu-20261218.exe', True)
        with self.assertRaises(ValueError):
            m.portable_qemu(self.root,True)

    @patch('manager.accelerated',side_effect=OSError('timeout'))
    @patch('urllib.request.urlopen')
    def test_measured_official_then_mirror(self,get,fast):
        get.side_effect = [OSError('offline'), Response(b'good')]
        with patch.object(m,'DIGEST',hashlib.sha256(b'good').hexdigest()):
            m.recovery(self.path,dict(China=True,Mirror='https://example.org/recovery.zip',DirectRecovery=True))
        self.assertEqual(get.call_args_list[0].args[0].full_url,m.RECOVERY)
        self.assertEqual(get.call_args_list[1].args[0].full_url,'https://example.org/recovery.zip')
        self.assertEqual(self.path.read_bytes(),b'good')

    @patch('manager.download',side_effect=SystemExit(20))
    @patch('shutil.which',return_value=None)
    def test_cancel_never_installs_winget(self,which,download):
        with patch('manager.find_qemu',return_value=None),self.assertRaises(SystemExit):
            m.ensure_qemu(self.root,True,True)
        which.assert_not_called()
        self.assertEqual(download.call_args.args[1][0][0],'7-Zip 官方')

    @patch('urllib.request.urlopen')
    def test_ignored_range_interruption_keeps_prefix(self,get):
        part = self.path.with_suffix('.part')
        part.write_bytes(b'good')
        body = Response(b'go')
        body.headers['Content-Length'] = '8'
        get.return_value = body
        with self.assertRaises(m.DownloadError) as err:
            m.download(self.path,[('mirror','https://test')],hashlib.sha256(b'goodfile').hexdigest())
        self.assertEqual(err.exception.code,'network')
        self.assertEqual(part.read_bytes(),b'good')
        self.assertEqual(list(self.root.iterdir()),[part])

    @patch('urllib.request.urlopen')
    def test_ignored_range_bad_digest_then_resume(self,get):
        part = self.path.with_suffix('.part')
        part.write_bytes(b'good')
        get.side_effect = [Response(b'wrong'), Response(b'goodfile',4,7)]
        m.download(self.path,[('mirror','https://a'),('official','https://b')],hashlib.sha256(b'goodfile').hexdigest())
        self.assertEqual(get.call_args.args[0].get_header('Range'),'bytes=4-')
        self.assertEqual(self.path.read_bytes(),b'goodfile')
        self.assertFalse(part.exists())

    @patch('urllib.request.urlopen')
    def test_416_completed_cache(self,get):
        from urllib.error import HTTPError
        part = self.path.with_suffix('.part')
        part.write_bytes(b'complete')
        get.side_effect=HTTPError('https://test',416,'range',{},None)
        m.download(self.path,[('mirror','https://test')],hashlib.sha256(b'complete').hexdigest())
        self.assertEqual(self.path.read_bytes(),b'complete')
        self.assertEqual(get.call_count,1)

    @patch('urllib.request.urlopen')
    def test_bad_range_retry_full(self,get):
        part = self.path.with_suffix('.part')
        part.write_bytes(b'abc')
        get.side_effect = [Response(b'abcdef',1,5),Response(b'abcdef')]
        m.download(self.path,[('mirror','https://test')],hashlib.sha256(b'abcdef').hexdigest())
        self.assertIsNone(get.call_args.args[0].get_header('Range'))
        self.assertEqual(self.path.read_bytes(),b'abcdef')
        self.assertFalse(part.exists())

    @patch('manager.download')
    @patch('manager.fastest_recovery',lambda _:None)
    @patch('manager.accelerated',side_effect=OSError(28,'full'))
    def test_full_disk_never_switches_route(self,fast,download):
        with self.assertRaises(OSError) as err:
            m.recovery(self.path,dict(China=True,Mirror=''))
        self.assertEqual(m.failure_code(err.exception),'space')
        download.assert_not_called()

class QemuRelease(unittest.TestCase):
    def test_runtime_and_setup_agree(self):
        root=Path(__file__).resolve().parent
        routes=(root/'routes.go').read_text(encoding='utf-8')
        for name,value in [('qemuBuild',m.QEMU_BUILD),('qemuVersion',m.QEMU_VERSION)]:
            self.assertIn(f'const {name} = "{value}"',routes)
        self.assertIn('qemu-'+m.QEMU_BUILD,(root/'page.html').read_text(encoding='utf-8'))
        self.assertTrue(m.QEMU_URL.endswith('/'+m.QEMU_BUILD[:4]+'/qemu-w64-setup-'+m.QEMU_BUILD+'.exe'))
        self.assertRegex(m.QEMU_HASH,r'^[0-9a-f]{128}$')
