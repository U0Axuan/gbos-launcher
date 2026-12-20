import unittest
from unittest.mock import Mock,patch
import vmops as v

class Media(unittest.TestCase):
    def test_duplex_opt_in(self):
        cmd=['qemu','-audiodev','dsound,id=audio0','-device','usb-audio,audiodev=audio0,bus=xhci.0']
        orig=cmd.copy()
        v.media_devices(cmd,{})
        self.assertEqual(orig,cmd)
        v.media_devices(cmd,{'Microphone':True})
        self.assertIn('hda-duplex,bus=gbhda.0,audiodev=audio0',cmd)
        with self.assertRaises(ValueError):
            v.media_devices(['qemu'],{'Microphone':True})
    def test_camera_filter(self):
        for bad in ('0000:abcd','1234:0000','1234:5678,hostbus=1'):
            with self.assertRaises(ValueError):
                v.media_devices(['qemu'],{'CameraID':bad})
        cmd=['qemu']
        with patch('subprocess.run',return_value=Mock(returncode=0,stdout=b'vendorid',stderr=b'')):
            v.media_devices(cmd,{'CameraID':'1234:5678'})
        self.assertEqual(cmd[-1],'usb-host,bus=xhci.0,vendorid=0x1234,productid=0x5678')
    def test_report(self):
        def command(cmd,**kwargs):
            self.assertEqual(cmd[:3],['adb','-s','selected'])
            out=''
            if 'get-current-user' in cmd:out='10'
            if 'users' in cmd:out='UserInfo{0:a:0} UserInfo{10:b:0}'
            if 'packages' in cmd and '-u' in cmd:out='package:io.gbos.companion'
            if 'logcat' in cmd:out='Process: com.example, PID: 12\njava.lang.UnsatisfiedLinkError: secret'
            return Mock(returncode=0,stdout=out)
        with patch('subprocess.run',side_effect=command):
            report=v.android_report('adb','selected')
        for mark in ['0 保留记录','10 保留记录','com.example','UnsatisfiedLinkError']:
            self.assertIn(mark,report)
        self.assertNotIn('secret',report)
