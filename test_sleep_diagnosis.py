import unittest
from unittest.mock import patch
import subprocess
import manager as m

class SleepDiagnosis(unittest.TestCase):
    @patch('manager.sleep_probe')
    def test_graphics_difference(self,probe):
        def attempt(exe,cfg,backend,detail):
            self.assertFalse(cfg['TCG'])
            if backend:
                detail.update(stage='保存快照',reason=m.sleep_reason('virtio-gpu-gl is not migratable','other'))
                return False
            return True
        probe.side_effect=attempt
        text=m.sleep_diagnosis(None,dict(TCG=False),'sdl')
        for expected in ['WHPX','保存快照','VirGL','无图形对照通过','正常关机']:
            self.assertIn(expected,text)
        self.assertEqual(probe.call_count,2)

    @patch('manager.sleep_probe')
    def test_timeout(self,probe):
        probe.side_effect=subprocess.TimeoutExpired('private path',45)
        text=m.sleep_diagnosis(None,dict(TCG=True),'gtk')
        self.assertIn('无图形对照失败',text)
        self.assertIn('超时',text)
        self.assertNotIn('private',text)

    @patch('manager.sleep_probe')
    def test_disk(self,probe):
        def fail(exe,cfg,backend,detail):
            detail['stage']='临时盘转换'
            raise PermissionError('private path')
        probe.side_effect=fail
        self.assertIn('临时盘转换',m.sleep_diagnosis(None,{},'sdl'))
        self.assertEqual(probe.call_count,1)
