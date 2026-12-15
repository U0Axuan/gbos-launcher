import unittest
import struct
from test_capacity import layout
from manager import growth_plan, check_data_layout


class Growth(unittest.TestCase):
    def test_grow(self):
        h,t,n=layout(16)
        total,old,start,front,back=growth_plan(h,t,64)
        self.assertEqual((total-old,old,start),(48*2097152,n,2048))
        self.assertEqual(struct.unpack_from('<I',front,458)[0],total-1)
        check_data_layout(front,back,total,64)
        growth_plan(front,back,128)

    def test_refuse(self):
        h,t,n=layout(16)
        for a,b,g in [(h,t,8),(h,t,16),(h,t,1025),(h,t[:-2],32),(h,b'X'+t[1:],32)]:
            with self.assertRaises(ValueError):
                growth_plan(a,b,g)

class PowerAndGraphics(unittest.TestCase):
    def test_save_rejected_never_quits(self):
        from pathlib import Path
        import tempfile, sys, vmops
        from unittest.mock import patch, Mock
        with tempfile.TemporaryDirectory() as tmp, patch.object(vmops.SleepImage,'present',return_value=False):
            image=vmops.SleepImage(Path(tmp)/'data.qcow2',None,[sys.executable],{'RAM':1})
            with patch('shutil.disk_usage',return_value=Mock(free=4*1024**3)):
                send=Mock()
                image.start(send)
                image.receive({'id':'human-monitor-command','return':'device does not support snapshots'},send)
                self.assertFalse(image.path.exists())
                self.assertFalse(image.saving)
                self.assertEqual(send.call_count,1)
                self.assertFalse(image.saved)

    def test_protected_modes(self):
        from pathlib import Path
        import tempfile, sys, vmops, manager
        from unittest.mock import patch, Mock
        with tempfile.TemporaryDirectory() as tmp, patch.object(vmops.SleepImage,'present',return_value=False):
            root=Path(tmp)
            for cfg in ({'Discard':True},{'ExtraISO':'dvd.iso'}):
                image=vmops.SleepImage(root/'data.qcow2',None,[sys.executable],cfg)
                send=Mock()
                image.start(send)
                send.assert_not_called()
            (root/'prepared').mkdir()
            (root/'prepared/userdata-virgl.sleep').touch()
            for act in ('update','grow','restore','launch','migrate'):
                with self.assertRaisesRegex(ValueError,'休眠'):
                    manager.run(root,act,{})

    def test_gl_fallback(self):
        from unittest.mock import patch
        from pathlib import Path
        import manager as m
        with patch.object(m,'kernel_test'), patch.object(m,'gpu_backend',side_effect=['sdl','gtk','sdl']), patch.object(m,'guest_test',side_effect=[RuntimeError(),None,RuntimeError()]) as probe:
            self.assertEqual(m.graphics_test(Path('exe'),None,{}),'gtk')
            self.assertFalse(probe.call_args.args[2])
            with self.assertRaises(RuntimeError):
                m.graphics_test(Path('exe'),None,{'Backend':'sdl'})
            self.assertEqual(probe.call_count,3)
