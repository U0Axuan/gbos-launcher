from pathlib import Path
import tempfile, sys, unittest
from unittest.mock import Mock,patch
import vmops as v


class SessionTests(unittest.TestCase):
    def test_disk_thread_targets_only_managed_os(self):
        plan=['qemu','-drive','if=none,id=os,format=qcow2,file=user','-device','virtio-blk-pci,drive=os','-device','virtio-blk-pci,drive=data']
        self.assertTrue(v.attach_disk_thread(plan))
        self.assertIn('virtio-blk-pci,drive=os,iothread=gbos_io',plan)
        self.assertIn('virtio-blk-pci,drive=data',plan)
        for cmd in (plan,['qemu'],['qemu','-device','virtio-blk-pci,drive=os']):
            original=cmd[:]
            self.assertFalse(v.attach_disk_thread(cmd))
            self.assertEqual(original,cmd)

    def image(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with patch.object(v.SleepImage,'present',return_value=False):
            return v.SleepImage(Path(folder.name)/'user.qcow2',None,[sys.executable],{})

    def test_sleep_ignores_unrelated_replies(self):
        img=self.image()
        img.required=0
        send=Mock(return_value=True)
        img.start(send)
        img.receive({'id':'human-monitor-command','return':'usb output'},send)
        self.assertEqual(img.expected,'sleep-save')
        self.assertTrue(img.path.exists())
        img.receive({'id':'sleep-save','return':''},send)
        img.receive({'id':'sleep-verify','return':'-- gbos-sleep-v1 0 B'},send)
        self.assertFalse(img.saved)
        self.assertTrue(img.path.exists())
        self.assertNotIn('quit',[x.args[0] for x in send.call_args_list])

    def test_refuse_unconfirmed_resume(self):
        img=self.image()
        img.loading=True
        img.path.touch()
        send=Mock(return_value=True)
        img.receive({'id':'qmp_capabilities','return':{}},send)
        img.receive({'id':'sleep-status','return':{'status':'running'}},send)
        send.assert_called_once_with('query-status',None,'sleep-status')
        self.assertTrue(img.path.exists())

    def test_control_disconnect_keeps_marker(self):
        img=self.image()
        img.required=0
        img.start(Mock(return_value=False))
        self.assertTrue(img.path.exists())
        self.assertIn('中断',img.notice)

    def test_timestamps(self):
        self.assertEqual(v.layer_times('16666667\n1 22 33\n1 0 3\n1 9223372036854775807 3\n2 22 5'),[22])
        self.assertIn('不足',v.frame_summary([1,2]))
        self.assertIn('60.0 FPS',v.frame_summary([16666667*n for n in range(60)]))
        self.assertIn('共 1 次',v.frame_summary([10000000*n for n in range(20)]+[300000000]))

    def test_frame_probe(self):
        batches=iter(range(9))
        def run(*args,**kw):
            if 'activities' in args:return 0,'topResumedActivity=ActivityRecord{a u10 com.example.play/.Main}'
            if '--list' in args:return 0,'SurfaceView[com.example.play2/.Main]\nSurfaceView[com.example.play/.Main](BLAST)#12'
            self.assertIn('com.example.play/',args[-1])
            end=next(batches)*30+60
            return 0,'\n'.join(f'1 {n*16666667} 3' for n in range(end-59,end+1))
        with patch.object(v.time,'sleep'):
            self.assertIn('60.0 FPS',v.foreground_report(run,True))

    def test_foreground_only(self):
        def run(*args,**kw):
            self.assertNotIn('start',args)
            if 'activities' in args:return 0,'mResumedActivity: ActivityRecord{d u10 com.example.play/.Main}'
            if 'package' in args:return 0,'versionName=1.0 primaryCpuAbi=arm64-v8a targetSdk=35 private=SECRET'
            if 'SurfaceFlinger' in args:return 0,'GLES: Google, SwiftShader'
            if 'ro.product.cpu.abilist' in args:return 0,'x86_64'
            return 1,''
        report=v.foreground_report(run,False)
        self.assertIn('主 ABI 不在',report)
        self.assertIn('软件渲染',report)
        self.assertNotIn('SECRET',report)
        self.assertIn('无法确认',v.foreground_report(lambda *a,**k:(1,''),True))

    def test_ignore_stale_surface(self):
        batches=iter(range(10))
        def run(*args,**kw):
            if 'activities' in args:return 0,'topResumedActivity=ActivityRecord{d u0 com.example.game/.Main}'
            if '--list' in args:return 0,'SurfaceView[com.example.game]#1\nSurfaceView[com.example.game]#2'
            if '#1' in args[-1]:return 0,'1 99000000000 3'
            end=next(batches)*30+60
            return 0,'\n'.join(f'1 {n*16666667} 3' for n in range(end-59,end+1))
        with patch.object(v.time,'sleep'):
            self.assertIn('60.0 FPS',v.foreground_report(run,True))

    def test_trial_user_scope(self):
        pkg='app.example'
        for uid,ok in [('1010022',True),('10022',False),('unknown',False)]:
            shell=Mock(side_effect=[(0,'41'),(0,f'UID PID NAME\n{uid} 41 {pkg}\n1010022 42 {pkg}')])
            self.assertEqual('当前用户主进程仍在' in v.trial_process(shell,pkg,'10'),ok)

    def test_failure_classification(self):
        self.assertIn('Wayland',v.trial_hints(['Wayland 渲染器创建失败'])[0])
        self.assertIn('无法',v.trial_hints(['原生库加载阶段'])[0])
        self.assertIn('动态链接',v.trial_hints(['原生库加载阶段','cannot locate symbol'])[0])
        self.assertEqual([],v.trial_hints(['SIGABRT']))

    def test_after_exit_abi(self):
        shell=Mock(side_effect=[(0,'package:/private/base.apk\npackage:/private/split.apk'),
                                (0,'primaryCpuAbi=arm64-v8a\nprivate=SECRET'),(0,'x86_64,x86'),(0,'0')])
        result=' '.join(v.game_environment(shell,'com.supercell.clashroyale','10'))
        self.assertIn('2 个 APK',result)
        self.assertIn('不在系统声明',result)
        self.assertIn('转译库 · 未声明',result)
        self.assertNotIn('private',result)
        self.assertNotIn('SECRET',result)
        self.assertIn('10',shell.call_args_list[0].args)
