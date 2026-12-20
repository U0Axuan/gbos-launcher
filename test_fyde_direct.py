import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import zipfile

import manager as m
import vmops as v


class FydeDirect(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_zip_cache_and_corruption(self):
        raw = bytes(512) + b'EFI PART' + bytes(1024)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('../escape.bin',raw)
        payload=buf.getvalue()
        response=Mock(status=200,headers={'Content-Length':str(len(payload))})
        response.geturl.return_value='https://download.fydeos.io/v23.2/test'
        response.read.side_effect=[payload,b'',payload,b'']
        from contextlib import nullcontext
        with patch.dict(m.FYDE_IMAGES,{'official:apu':('apu',hashlib.sha256(payload).hexdigest())}),patch('urllib.request.urlopen',return_value=nullcontext(response)) as fetch:
            path=Path(m.fyde_image(self.root,'official:apu'))
            self.assertEqual(path.read_bytes(),raw)
            self.assertIn('download.fydeos.io/v23.2/FydeOS_for_PC_apu_v23.2-com.bin.zip',fetch.call_args.args[0].full_url)
            self.assertFalse((self.root/'escape.bin').exists())
            m.fyde_image(self.root,'official:apu')
            self.assertEqual(fetch.call_count,1)
            path.write_bytes(b'corrupt')
            m.fyde_image(self.root,'official:apu')
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(path.read_bytes(),raw)

    def test_bad_gpt(self):
        def download(target, sources, sha):
            with zipfile.ZipFile(target,'w') as z:
                z.writestr('disk.bin',bytes(2048))
        with patch.object(m,'download',side_effect=download):
            with self.assertRaisesRegex(ValueError,'GPT'):
                m.fyde_image(self.root,'official:iris')
            self.assertFalse(list(self.root.rglob('*.tmp')))
            self.assertFalse(list(self.root.rglob('*.bin')))

    def test_local_does_not_fetch(self):
        with patch.object(m,'download') as fetch:
            self.assertEqual(m.fyde_image(self.root,'D:/pc.bin'),'D:/pc.bin')
            fetch.assert_not_called()

    def test_adb_push_and_install(self):
        addr='127.0.0.1:9654'
        def run(cmd,**kwargs):
            if 'sha256sum' in cmd[-1]:return Mock(stdout=hashlib.sha256(b'test').hexdigest())
            if 'content query' in cmd[-1]:return Mock(stdout='Row: 0 _id=42, _size=4')
            if 'echo moved' in cmd[-1]:return Mock(stdout='moved')
            return Mock(stdout='Success' if 'install' in cmd else '1')
        with patch('subprocess.run',side_effect=run) as proc:
            for mode in ['push','install']:
                (self.root/'request').write_text('99\n'+mode+'\n测试 文件.apk',encoding='utf-8')
                (self.root/'payload').write_bytes(b'test')
                result=v.direct_file('adb',addr,self.root,99)
                cmd=proc.call_args.args[0]
                if mode=="install": self.assertEqual(cmd[:4],['adb','-s',addr,mode])
                if mode=='push':
                    self.assertIn('已校验',result)
                    self.assertIn('/storage/emulated/1/Download/GBOS/测试 文件.apk',result)
                else:
                    self.assertTrue(cmd[-1].endswith('.apk'))

    def test_reject_wrong_session_and_unsafe_name(self):
        with patch('subprocess.run') as proc:
            for req in ['101\npush\nx.txt','99\npush\n../target','99\ninstall\nx;id.apk']:
                (self.root/'request').write_text(req)
                with self.assertRaises(ValueError):
                    v.direct_file('adb','127.0.0.1:4321',self.root,99)
            proc.assert_not_called()

class SystemDisk(unittest.TestCase):
    def test_install_and_boot(self):
        import shutil
        if not shutil.which('qemu-img'):
            self.skipTest('qemu-utils')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'share').mkdir()
            (root/'share/edk2-x86_64-code.fd').touch()
            source=root/'test,usb.bin'
            source.write_bytes(bytes(512)+b'EFI PART')
            disk=m.fyde_disk(root,'qemu-img','install',64)
            cfg=dict(FydeMode='install',Target=str(source),CPU=2,RAM=4)
            cmd=m.fyde_command(root,cfg,disk)
            self.assertTrue(any('usb-storage' in str(s) for s in cmd))
            self.assertTrue(any('snapshot=on' in str(s) for s in cmd))
            with self.assertRaises(ValueError):
                m.fyde_disk(root,'qemu-img','install',64)
            source.unlink()
            cmd=m.fyde_command(root,dict(cfg,FydeMode='disk'),m.fyde_disk(root,'qemu-img','disk',64))
            self.assertNotIn('snapshot=on',str(cmd))
            self.assertIn('GBOSFYDE,bootindex=1',str(cmd))
            self.assertNotIn('usb.bin',str(cmd))
            self.assertIsNone(m.fyde_disk(root,'qemu-img','live',64))
