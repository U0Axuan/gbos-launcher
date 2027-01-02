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
        def boot(cmd, **kw):
            if '-kernel' in cmd:
                self.assertIn('noxsaves clearcpuid=321',cmd[-1])
                self.assertNotIn('-drive',cmd)
                (Path(kw['cwd'])/'kernel.log').write_bytes(b"using 'standard' format.\nGBOS_LINUX_AVX_OK")
                return Mock(returncode=0)
            return Mock(returncode=33)
        with patch('subprocess.run',side_effect=boot) as run, patch.object(m,'gpu_backend',return_value='sdl'):
            m.graphics_test(Path('qemu.exe'), Path('kernel'), dict(CPU=4,StandardXSAVE=True))
            self.assertEqual(run.call_count,2)
            cmd=run.call_args.args[0]
            self.assertIn('whpx',cmd)
            self.assertIn('sdl,gl=on',cmd)
            self.assertNotIn('qcow2',str(cmd))
            self.assertFalse(Path(run.call_args.kwargs['cwd']).exists())

    def test_protect_disks(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m,'gpu_build') as build:
            root=Path(tmp)
            d=root/'prepared'
            d.mkdir()
            for name in ('base.qcow2','userdata-virgl.qcow2'):
                (d/name).write_bytes(b'original')
            with self.assertRaises(ValueError):
                m.prepare_gpu(root,None,{})
            (d/'base-virgl.qcow2').write_bytes(b'existing')
            m.prepare_gpu(root,None,{})
            build.assert_not_called()
            self.assertEqual((d/'userdata-virgl.qcow2').read_bytes(),b'original')

    def test_no_silent_success(self):
        with patch('subprocess.run',return_value=Mock(returncode=0,stderr=b'')):
            with self.assertRaises(RuntimeError):
                m.guest_test(Path('qemu.exe'),'.',True)

class PortableBuildTests(unittest.TestCase):
    def test_gpt(self):
        import gpu_builder as gpu
        import struct
        import zlib
        data = bytearray(34*512)
        data[512:520] = b'EFI PART'
        data[1080:1096] = 'GBVENDOR'.encode('utf-16le')
        struct.pack_into('<QQ',data,1056,4096,8191)
        struct.pack_into('<QIII',data,584,2,128,128,zlib.crc32(data[1024:]))
        self.assertEqual(gpu.gpu_region(data),(2097152,2097152))
        data[1100] = 1
        with self.assertRaises(ValueError):
            gpu.gpu_region(data)
        with self.assertRaises(ValueError):
            gpu.gpu_region(b'')

    def test_cached_base_no_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m,'gpu_build') as build, \
                patch.object(m,'recovery',side_effect=AssertionError), patch.object(m,'download') as download:
            root = Path(tmp)
            (root/'prepared').mkdir()
            (root/'prepared/base.qcow2').touch()
            (root/'assets').mkdir()
            (root/'.version').write_text(m.PIN)
            for name in ('mesa-virgl.tar.gz','plat_file_contexts.zlib'):
                (root/'assets'/name).touch()
            m.prepare_gpu(root,None,{'China':True})
            self.assertEqual(download.call_count,len(m.GPU_PACKAGES))
            for call in download.call_args_list:
                target, sources, checksum=call.args
                self.assertEqual([s[1].split("/")[2] for s in sources[:4]],["mirrors.ustc.edu.cn","mirrors.tuna.tsinghua.edu.cn","mirrors.aliyun.com","mirrors.huaweicloud.com"])
                self.assertEqual(target.stem,checksum)
                self.assertEqual(len(checksum),64)
            build.assert_called_once()
            self.assertFalse(build.call_args.kwargs['bluetooth'])
            m.prepare_gpu(root,None,{'BluetoothID':'8087:0032'})
            self.assertTrue(build.call_args.kwargs['bluetooth'])

    def test_no_publish_on_guest_failure(self):
        import gpu_builder as gpu
        with tempfile.TemporaryDirectory() as tmp, patch.object(gpu,'gpu_ramdisk'), \
                patch.object(gpu,'gpu_region',return_value=(1048576,4096)), \
                patch.object(gpu.subprocess,'run') as run:
            root=Path(tmp)
            def fake(cmd,**kw):
                (kw['cwd']/'gpt').touch()
                return Mock(stdout=b'')
            run.side_effect=fake
            with self.assertRaisesRegex(RuntimeError,'未确认'):
                gpu.gpu_build(root,root/'qemu-img.exe',root,[],lambda *a: None)
            self.assertFalse(list(root.iterdir()))
            args=run.call_args.args[0]
            self.assertIn('-nic',args)
            self.assertEqual(args[args.index('-nic')+1],'none')
            self.assertNotIn('userdata',str(args))

class TestLinuxProbe(unittest.TestCase):
    def test_inconsistent_xsave(self):
        def boot(cmd,**kw):
            (Path(kw['cwd'])/'kernel.log').write_bytes(b'XSAVE consistency problem: size 832 != kernel_size 576')
            return Mock(returncode=0)
        with patch('subprocess.run',side_effect=boot) as run, self.assertRaisesRegex(RuntimeError,'XSAVE'):
            m.graphics_test(Path('exe'),Path('kernel'),dict(CPU=4))
        self.assertEqual(run.call_count,1)

    def test_conflict(self):
        for arg in ['noxsave','clearcpuid=23']:
            with self.assertRaises(ValueError):
                vmops.xsave_cmdline('root=/dev/ram '+arg)
        self.assertEqual(vmops.xsave_cmdline('rdinit=/preinit'),'rdinit=/preinit noxsaves clearcpuid=321')

class TestQemuUpgrade(unittest.TestCase):
    def test_legacy_never_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root/'qemu'
            old.mkdir()
            for name in ('qemu-img.exe', 'qemu-system-x86_64.exe'):
                (old/name).touch()
            self.assertIsNone(m.find_qemu(root))
            with patch.object(m, 'portable_qemu', side_effect=ValueError('checksum')):
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    m.ensure_qemu(root)
            self.assertTrue((old/'qemu-img.exe').exists())

    def test_sha512_cache(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'setup.exe'
            path.write_bytes(b'test')
            expected = hashlib.sha512(b'test').hexdigest()
            self.assertTrue(m.matches_download(path, expected))
            path.write_bytes(b'corrupt')
            self.assertFalse(m.matches_download(path, expected))

class BluetoothVendor(unittest.TestCase):
    @unittest.skipIf(os.name=='nt','POSIX shell fixture')
    def test_vendor_policy(self):
        import gpu_builder as gpu
        block=gpu.GPU_INIT.split(b'if [ -f /keep-bluetooth ]; then',1)[1].split(b'\nfi\n',1)[0]
        script=b'if [ -f keep-bluetooth ]; then'+block+b'\nfi\n'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for folder in ('etc/init','etc/vintf/manifest','etc/permissions'):
                (root/folder).mkdir(parents=True)
            rc=root/'etc/init/bluetooth-service-desktop.rc'
            xml=root/'etc/vintf/manifest/bluetooth-service-desktop.xml'
            marker=root/'keep-bluetooth'
            marker.touch()
            def execute():
                return subprocess.run(['sh','-eu'],input=script,cwd=root,capture_output=True)
            self.assertNotEqual(execute().returncode,0)
            rc.write_text('service bluetooth')
            xml.write_text('<manifest/>')
            self.assertEqual(execute().returncode,0)
            self.assertEqual(rc.read_text(),'service bluetooth')
            self.assertEqual(xml.read_text(),'<manifest/>')
            self.assertFalse(list((root/'etc/permissions').iterdir()))
            marker.unlink()
            self.assertEqual(execute().returncode,0)
            self.assertFalse(rc.read_bytes())
            self.assertIn('unavailable-feature',(root/'etc/permissions/android.hardware.bluetooth_le.xml').read_text())

    def test_existing_disks_untouched(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m,'gpu_build') as build:
            root=Path(tmp)
            (root/'prepared').mkdir()
            for prefix in ('base','userdata'):
                (root/'prepared'/(prefix+'-virgl.qcow2')).write_bytes(b'protected')
            m.prepare_gpu(root,None,{'BluetoothID':'8087:0032'})
            build.assert_not_called()
            for disk in (root/'prepared').iterdir():
                self.assertEqual(disk.read_bytes(),b'protected')

@unittest.skipIf(os.name=='nt','POSIX shell fixture')
class PastelVendor(unittest.TestCase):
    def setUp(self):
        import gpu_builder as gpu
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.props=self.root/'build.prop'
        self.props.write_text('ro.hardware.egl=angle\nro.hardware.vulkan=intel\nro.hwui.use_vulkan=true\nro.gfx.angle.supported=true\n')
        self.driver=self.root/'lib64/hw/vulkan.pastel.so'
        self.driver.parent.mkdir(parents=True)
        self.driver.write_bytes(b'fixture')
        self.driver.with_name('vulkan.intel.so').touch()
        self.xml=self.root/'etc/permissions/android.hardware.vulkan.level.xml'
        self.xml.parent.mkdir(parents=True)
        self.xml.write_text('original')
        self.marker=self.root/'keep-pastel'
        self.script=gpu.GPU_INIT.split(b'test -s lib64/libgallium_dri.so\n',1)[1].split(b'if [ -f /keep-bluetooth ]',1)[0].replace(b'/keep-pastel',b'keep-pastel')

    def execute(self):
        return subprocess.run(['sh','-eu'],input=self.script,cwd=self.root,capture_output=True)

    def test_default(self):
        self.assertEqual(self.execute().returncode,0)
        self.assertFalse(self.driver.exists())
        self.assertFalse(self.xml.exists())
        self.assertNotIn('ro.hardware.vulkan=',self.props.read_text())

    def test_pastel(self):
        self.marker.touch()
        for _ in range(2):
            self.assertEqual(self.execute().returncode,0)
        lines=self.props.read_text().splitlines()
        self.assertEqual(lines.count('ro.hardware.vulkan=pastel'),1)
        self.assertIn('ro.hardware.egl=mesa',lines)
        self.assertIn('ro.hwui.use_vulkan=false',lines)
        self.assertIn('ro.gfx.angle.supported=false',lines)
        self.assertEqual(self.xml.read_text(),'original')
        self.assertTrue(self.driver.exists())
        self.assertFalse(self.driver.with_name('vulkan.intel.so').exists())

    def test_missing(self):
        self.marker.touch()
        self.driver.write_bytes(b'')
        result=self.execute()
        self.assertNotEqual(result.returncode,0)
        self.assertIn(b'GBOS_NO_PASTEL',result.stdout)

class PastelBuild(unittest.TestCase):
    def test_marker_required(self):
        import gpu_builder as gpu
        with tempfile.TemporaryDirectory() as tmp, patch.object(gpu,'gpu_ramdisk') as pack, \
                patch.object(gpu,'gpu_region',return_value=(1048576,4096)), \
                patch.object(gpu.subprocess,'run') as run:
            root=Path(tmp)
            def fake(cmd,**kw):
                (kw['cwd']/'gpt').touch()
                (kw['cwd']/'console').write_bytes(b'GBOS_BT_VENDOR_PRESERVED\nGBOS_VENDOR_OK\n')
                return Mock(stdout=b'')
            run.side_effect=fake
            with self.assertRaisesRegex(RuntimeError,'Pastel'):
                gpu.gpu_build(root,root/'qemu-img.exe',root,[],lambda *a: None,bluetooth=True,pastel=True)
            self.assertEqual(pack.call_args.kwargs['blobs'],{'keep-bluetooth':b'1','keep-pastel':b'1'})
            self.assertFalse(list(root.iterdir()))

@unittest.skipIf(os.name=='nt','POSIX shell fixture')
class IsolatedVulkan(unittest.TestCase):
    def test_vulkan_without_bluetooth(self):
        import gpu_builder as gpu
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for folder in ('lib64/hw','etc/init','etc/vintf/manifest','etc/permissions'):
                (root/folder).mkdir(parents=True)
            (root/'build.prop').write_text('ro.hardware.egl=angle\nro.hardware.vulkan=intel\n')
            (root/'keep-pastel').touch()
            (root/'lib64/hw/vulkan.pastel.so').write_bytes(b'fixture')
            script=gpu.GPU_INIT.split(b'test -s lib64/libgallium_dri.so\n',1)[1].split(b'cd /work\n',1)[0]
            subprocess.run(['sh','-eu'],cwd=root,input=script.replace(b'/keep-',b'keep-'),check=True)
            self.assertIn('ro.hardware.vulkan=pastel',(root/'build.prop').read_text())
            self.assertIn('unavailable-feature',(root/'etc/permissions/android.hardware.bluetooth.xml').read_text())
            self.assertEqual((root/'etc/init/bluetooth-service-desktop.rc').read_bytes(),b'')
