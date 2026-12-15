import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import manager as m
import vmops as v


class Devices(unittest.TestCase):
    def test_change_hardware(self):
        cmd=['-drive','if=none,id=os,format=qcow2,file=u','-device','usb-mouse,bus=xhci.0',
             '-netdev','user,id=net0','-device','virtio-net-pci,netdev=net0']
        v.configure_devices(cmd,dict(Discard=True,Tablet=True,RNG=True,LocalTime=True,
                                     MAC='02:00:00:00:00:01',NIC='e1000e'))
        self.assertIn('snapshot=on',cmd[1])
        self.assertIn('usb-tablet,bus=xhci.0',cmd)
        self.assertIn('e1000e,netdev=net0,mac=02:00:00:00:00:01',cmd)
        self.assertIn('virtio-rng-pci',cmd)
        self.assertIn('base=localtime',cmd)
        self.assertNotIn('hostfwd',str(cmd))

    def test_battery_loopback(self):
        cmd=['-netdev','user,id=net0']
        _, endpoint=v.configure_devices(cmd,dict(Battery=True,ADB='adb'))
        self.assertTrue(endpoint.startswith('127.0.0.1:'))
        self.assertIn('hostfwd=tcp:'+endpoint+'-:5555',cmd[-1])
        with self.assertRaises(ValueError):
            v.configure_devices([],dict(Offline=True,Battery=True))

    def test_battery_verification(self):
        stop = Mock()
        stop.is_set.return_value=stop.wait.return_value=False
        for ok in (True,False):
            def shell(args,**kw):
                output='level: 100\nAC powered: true\nstatus: 5\npresent: true' if ok else 'level: 0'
                return Mock(stdout=output if 'dumpsys' in args else '1')
            with patch('subprocess.run',side_effect=shell) as run:
                v.battery_worker('adb','127.0.0.1:12345',stop)
                self.assertEqual(any('reset' in c.args[0] for c in run.call_args_list),not ok)

    def test_live_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'share').mkdir()
            (root/'share/edk2-x86_64-code.fd').touch()
            img=root/'a,b.bin'
            cfg=dict(Target=str(img),Offline=True,CPU=4,RAM=5)
            img.touch()
            with self.assertRaises(ValueError):
                m.fyde_command(root,cfg)
            img.write_bytes(bytes(512)+b'EFI PART')
            cmd=m.fyde_command(root,cfg)
            self.assertIn('snapshot=on',next(x for x in cmd if 'id=live,' in str(x)))
            self.assertIn('readonly=on',cmd[cmd.index('-drive')+1])
            self.assertIn('a,,b.bin',str(cmd))
            self.assertNotIn('prepared',str(cmd))
            self.assertEqual(cmd[cmd.index('-nic')+1],'none')

    def test_first_install_virgl(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def assemble(*args):
                (root/'prepared').mkdir()
                for name in m.DISKS:
                    (root/'prepared'/name).touch()
            with patch.object(m,'install_code'), patch.object(m,'ensure_qemu'), patch.object(m,'find_qemu',return_value=root), patch.object(m,'gpu_backend',return_value='sdl'), patch.object(m,'recovery'), patch.object(m,'assemble_disk',side_effect=assemble), patch.object(m,'prepare_gpu') as build, patch.object(m,'launch_vm') as launch:
                m.run(root,'virgl',dict(China=True,Full=False,CPU=4,RAM=5,Screen='1600x900',BuildGPU=True,StandardXSAVE=True,Offline=True))
                build.assert_called_once()
                self.assertIn('virgl',launch.call_args.args[1])
                self.assertIn('--offline',launch.call_args.args[1])
                self.assertTrue(launch.call_args.kwargs['standard_xsave'])

    def test_preflight_invalidates_on_driver_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'prepared').mkdir()
            (root/'prepared/kernel').touch()
            exe=root/'qemu'
            exe.touch()
            cfg=dict(HostFingerprint='one',CPU=4)
            with patch.object(m,'graphics_test') as probe:
                m.preflight(root,exe,cfg)
                m.preflight(root,exe,cfg)
                self.assertEqual(probe.call_count,1)
                cfg['HostFingerprint']='two'
                probe.side_effect=ValueError('GPU')
                for _ in range(2):
                    with self.assertRaises(ValueError):
                        m.preflight(root,exe,cfg)
                self.assertEqual(probe.call_count,3)

    def test_renderer_probe_no_battery_changes(self):
        result={}
        stop=Mock()
        stop.wait.return_value=False
        def call(args, **kwargs):
            return Mock(stdout='GLES: Google, SwiftShader' if 'SurfaceFlinger' in args else '1')
        with patch('subprocess.run',side_effect=call) as run:
            v.battery_worker('adb','127.0.0.1:23456',stop,result,False)
            self.assertTrue(result['boot'])
            self.assertIn('软件渲染',result['renderer'])
            self.assertFalse(any('battery' in c.args[0] for c in run.call_args_list))
