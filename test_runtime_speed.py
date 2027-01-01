import os
from pathlib import Path
import tempfile
import unittest
import vmops as vm


class RuntimeSpeed(unittest.TestCase):
    def test_idle_budget_and_append(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'serial.log'
            tail = vm.SerialTail(path)
            with self.assertRaises(FileNotFoundError):
                tail.read_changes(0)
            path.write_bytes(b'x'*200000)
            self.assertEqual(sum(len(tail.read_changes(t)) for t in range(60)), 12*131072)
            with path.open('ab') as out:
                out.write(b'Kernel panic - not syncing')
            self.assertTrue(vm.panic_reason(tail.read_changes(59)))
            path.write_bytes(b'Linux version')
            self.assertEqual(tail.read_changes(60), b'Linux version')

    def test_same_size_stale_timestamp(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'serial.log'
            path.write_bytes(b'abc')
            tail = vm.SerialTail(path)
            self.assertEqual(tail.read_changes(0), b'abc')
            stamp = path.stat().st_mtime_ns
            path.write_bytes(b'xyz')
            os.utime(path, ns=(stamp, stamp))
            self.assertEqual(tail.read_changes(5), b'xyz')

    def test_preview_capture_follows_reader(self):
        from unittest.mock import Mock, patch
        with tempfile.TemporaryDirectory() as folder:
            control = Path(folder)/'vm.power'
            control.write_text('preview')
            serial = Path(folder)/'serial.log'
            serial.touch()
            proc = Mock(stdout=[], pid=123, returncode=0)
            proc.poll.side_effect = [None]*12 + [0]
            frames = []
            ticks = []
            def send(proc, name, args, ident):
                if name == 'screendump':
                    Path(args['filename']).touch()
                    frames.append(len(ticks)+1)
            def report(*args, **kw):
                ticks.append(kw['Preview'])
                if len(ticks) in (2,4):
                    control.with_suffix('.viewing').touch()
            queue = Mock()
            def receive(timeout):
                if not ticks:
                    return {'id':'qmp_capabilities','return':{}}
                if frames and frames[-1] == len(ticks):
                    return {'id':'screendump','return':{}}
                return {}
            queue.get.side_effect = receive
            with patch.object(vm.queue,'Queue',return_value=queue), patch.object(vm,'request',send), \
                    patch.object(vm.time,'monotonic',side_effect=range(100,113)), \
                    patch.object(vm.ProcessMeter,'sample',return_value={}):
                with self.assertRaises(vm.UnconfirmedShutdown):
                    vm.monitor(proc,control,serial,report)
            self.assertEqual(frames,[1,3,5])
            self.assertTrue(all(ticks))

    def test_virgl_reuse_and_fallback(self):
        import manager as m
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            prepared = root/'prepared'
            prepared.mkdir()
            (prepared/'kernel').touch()
            exe = root/'qemu'
            exe.touch()
            cfg = dict(HostFingerprint='driver')
            with patch.object(m,'graphics_test',return_value='gtk') as probe, patch.object(m,'gpu_backend',return_value='sdl') as scan:
                for _ in range(2):
                    self.assertEqual(m.launch_backend(root,exe,cfg),'gtk')
                probe.assert_called_once()
                scan.assert_not_called()
                (prepared/'.unclean-virgl').touch()
                self.assertEqual(m.launch_backend(root,exe,cfg),'gtk')
                self.assertEqual(probe.call_count,2)
                self.assertEqual(m.launch_backend(root,exe,{}),'sdl')
                scan.assert_called_once()
                with patch.object(m,'preflight',return_value='invalid'):
                    self.assertEqual(m.launch_backend(root,exe,cfg),'sdl')

    def test_boot_probe_reuses_connection_until_error(self):
        import subprocess
        from unittest.mock import Mock,patch
        stop=Mock()
        stop.wait.return_value=False
        values=iter(['0','0',None,'1'])
        def run(args,**kw):
            if 'getprop' not in args:
                return Mock(stdout='')
            value=next(values)
            if value is None:
                raise subprocess.CalledProcessError(1,args)
            return Mock(stdout=value)
        result={}
        with patch.object(vm.subprocess,'run',side_effect=run) as calls:
            vm.battery_worker('adb','local',stop,result,False,True,False)
        self.assertTrue(result['boot'])
        self.assertEqual(sum(c.args[0][1]=='connect' for c in calls.call_args_list),2)
