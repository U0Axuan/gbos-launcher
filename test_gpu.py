import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import manager as m
import vmops


class TestGPU(unittest.TestCase):
    def test_required_device(self):
        with patch('subprocess.run',return_value=Mock(stdout=b'virtio-gpu-pci',stderr=b'')):
            with self.assertRaisesRegex(RuntimeError,'virtio-gpu-gl'):
                m.gpu_backend('qemu')
        with patch('subprocess.run',side_effect=[Mock(stdout=b'virtio-gpu-gl-pci',stderr=b''),
                                               Mock(stdout=b'gtk\nsdl\n',stderr=b'')]):
            self.assertEqual(m.gpu_backend('qemu'),'sdl')

    def test_guest_plan(self):
        cmd=['-accel','whpx','-device','virtio-gpu-gl-pci,addr=02.0','-display','sdl,gl=on']
        vmops.check_gpu_plan(cmd,False)
        for bad in (cmd[:-2],cmd[:-1]+['sdl'],['-accel','tcg']+cmd[2:]):
            with self.assertRaises(ValueError):
                vmops.check_gpu_plan(bad,False)

    def test_guest_probe(self):
        self.assertEqual(m.AVX_BOOT[-2:],b'\x55\xaa')
        self.assertEqual(len(m.AVX_BOOT),512)
        with patch('subprocess.run',return_value=Mock(returncode=33)) as run, patch.object(m,'gpu_backend',return_value='sdl'):
            m.graphics_test(Path('qemu.exe'),False)
            self.assertEqual(run.call_count,2)
            cmd=run.call_args.args[0]
            self.assertIn('whpx',cmd)
            self.assertIn('sdl,gl=on',cmd)
            self.assertNotIn('qcow2',str(cmd))
            self.assertFalse(Path(run.call_args.kwargs['cwd']).exists())

    def test_wsl(self):
        with patch.dict(os.environ,SystemRoot='C:/Windows'), patch('subprocess.run') as run:
            run.return_value.stdout='docker-desktop\r\nUbuntu-24.04\r\n'.encode('utf-16le')
            self.assertEqual(m.linux_builder()[2],'Ubuntu-24.04')
            run.return_value.stdout=b'docker-desktop'
            with self.assertRaises(RuntimeError):
                m.linux_builder()

    def test_protect_disks(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m,'linux_builder') as linux:
            root=Path(tmp)
            d=root/'prepared'
            d.mkdir()
            for name in ('base.qcow2','userdata-virgl.qcow2'):
                (d/name).write_bytes(b'original')
            with self.assertRaises(ValueError):
                m.prepare_gpu(root,None,{})
            (d/'base-virgl.qcow2').write_bytes(b'existing')
            m.prepare_gpu(root,None,{})
            linux.assert_not_called()
            self.assertEqual((d/'userdata-virgl.qcow2').read_bytes(),b'original')

    def test_no_silent_success(self):
        with patch('subprocess.run',return_value=Mock(returncode=0,stderr=b'')):
            with self.assertRaises(RuntimeError):
                m.guest_test(Path('qemu.exe'),'.',True)
