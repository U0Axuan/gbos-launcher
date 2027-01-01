import hashlib
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
import vmops as vm

class LiveTests(unittest.TestCase):
    addr='127.0.0.1:41875'
    def live(self):
        return vm.LiveADB(('adb',self.addr),None,threading.Event(),Path('unused'),321,False)

    def test_only_selected_vm(self):
        def run(cmd,**kw):
            self.assertNotIn('kill-server',cmd)
            if cmd[1] in ('connect','disconnect'):
                self.assertEqual(cmd[2:], [self.addr])
            else:
                self.assertEqual(cmd[1:3],['-s',self.addr])
            return Mock(returncode=0,stderr='',stdout={'get-state':'device','sys.boot_completed':'1'}.get(cmd[-1],''))
        live=self.live()
        with patch('subprocess.run',side_effect=run) as proc:
            live.worker('repair')
            self.assertTrue(live.events.get_nowait()[2])
            live.worker('power')
            self.assertTrue(live.events.get_nowait()[2])
            self.assertEqual(proc.call_args.args[0][-4:],['shell','svc','power','shutdown'])

    def test_prompt_and_offline(self):
        for state,label in [('unauthorized','未授权'),('offline','离线')]:
            with patch('subprocess.run',return_value=Mock(returncode=1,stderr=state,stdout='')) as p:
                live=self.live()
                live.worker('power')
                _,note,ok=live.events.get_nowait()
                self.assertFalse(ok)
                self.assertIn(label,note)
                self.assertFalse(any('shutdown' in c.args[0] for c in p.call_args_list))

    def test_no_confirmation_on_bad_hash_or_missing_index(self):
        with tempfile.TemporaryDirectory() as d:
            inbox=Path(d)
            (inbox/'request').write_text('321\npush\nabc.txt')
            (inbox/'payload').write_bytes(b'abc')
            for valid in [True,False]:
                def run(cmd,**kw):
                    data='1'
                    if 'get-current-user' in cmd[-1]:data='10'
                    if 'echo moved' in cmd[-1]:data='moved'
                    if 'sha256sum' in cmd[-1]:data=hashlib.sha256(b'abc' if valid else b'bad').hexdigest()
                    return Mock(stdout=data)
                with patch('subprocess.run',side_effect=run),patch('time.sleep'):
                    note=vm.direct_file('adb',self.addr,inbox,321)
                    self.assertIn('/storage/emulated/10/Download/GBOS/abc.txt',note)
                    self.assertNotIn('已校验',note)

    def test_tools_restrictions_and_signature(self):
        for error,reason in [('INSTALL_FAILED_UPDATE_INCOMPATIBLE','签名冲突'),('INSTALL_FAILED_USER_RESTRICTED','限制安装'),('INSTALL_FAILED_INSUFFICIENT_STORAGE','清理')]:
            def call(cmd,**kwargs):
                if 'get-current-user' in cmd:return Mock(returncode=0,stdout='10',stderr='')
                if 'install' in cmd:
                    self.assertIn('10',cmd)
                    return Mock(returncode=1,stdout='',stderr='Failure ['+error+']')
                return Mock(returncode=0,stdout='',stderr='')
            with patch('subprocess.run',side_effect=call) as proc:
                note=vm.guest_tools('adb',self.addr,Path('assets/GBOS-Guest-Tools.apk'))
                self.assertIn(reason,note)
                self.assertIn(error,note)
                self.assertIn('rm',proc.call_args.args[0])
                self.assertFalse(any('uninstall' in c.args[0] for c in proc.call_args_list))

    def test_ready_poll_and_reboot(self):
        live=self.live()
        for value,ready in [('1',True),('0',False)]:
            live.note='已连接 · Android 已就绪'
            with patch('subprocess.run',return_value=Mock(returncode=0,stdout=value,stderr='')) as run:
                live.worker('check')
                self.assertEqual(live.events.get_nowait()[2],ready)
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0],['adb','-s',self.addr,'shell','getprop','sys.boot_completed'])

    def test_ready_poll_lost_transport(self):
        live=self.live()
        live.note='已连接 · Android 已就绪'
        with patch('subprocess.run',side_effect=[Mock(returncode=1,stdout='',stderr='error'),
                                                Mock(returncode=1,stdout='',stderr='offline')]) as run:
            live.worker('check')
            _,note,ok=live.events.get_nowait()
            self.assertFalse(ok)
            self.assertIn('离线',note)
            self.assertEqual(run.call_args.args[0][-1],'get-state')
