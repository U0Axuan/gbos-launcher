package io.gbos.companion;

import android.app.Activity;
import android.content.pm.PackageManager;
import android.hardware.camera2.CameraManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.SystemClock;
import android.widget.TextView;

final class InputCheck {
    static final int REQUEST = 83;
    private final Activity activity;
    private final TextView label;
    private volatile int generation;
    private boolean active;

    InputCheck(Activity a, TextView view) {
        activity=a;
        label=view;
        describe();
    }
    void describe() {
        try {
            int count=activity.getSystemService(CameraManager.class).getCameraIdList().length;
            label.setText("Android 可见摄像头 "+count+" 台 · 录音测试仅测音量，不保存、不上传");
        } catch(Exception e) {
            label.setText("无法读取摄像头列表 · 录音测试仅测音量，不保存、不上传");
        }
    }
    void cancel() {
        generation++;
        if(active)label.setText("录音测试已停止");
        active=false;
    }
    void start() {
        if(active)return;
        String mic=android.Manifest.permission.RECORD_AUDIO;
        if(activity.checkSelfPermission(mic)!=PackageManager.PERMISSION_GRANTED){
            activity.requestPermissions(new String[]{mic},REQUEST);
            return;
        }
        int id=++generation;
        active=true;
        label.setText("请对麦克风说话，3 秒后自动停止");
        new Thread(()->{
            String result;
            try { result=measure(id); }
            catch(RuntimeException e){result="无法打开录音设备，请检查系统权限、声卡和麦克风占用";}
            final String message=result;
            activity.runOnUiThread(()->{
                if(id==generation){active=false;label.setText(message);}
            });
        },"GBOS input check").start();
    }
    private String measure(int id) {
        int channel=AudioFormat.CHANNEL_IN_MONO, format=AudioFormat.ENCODING_PCM_16BIT;
        int size=AudioRecord.getMinBufferSize(48000,channel,format);
        if(size<=0)return "未找到可用的 48 kHz 单声道输入";
        AudioRecord rec=new AudioRecord(MediaRecorder.AudioSource.MIC,48000,channel,format,Math.max(size,8192));
        try {
            if(id!=generation || rec.getState()!=AudioRecord.STATE_INITIALIZED)return "录音设备未就绪";
            rec.startRecording();
            long end=SystemClock.elapsedRealtime()+3000;
            int peak=0,total=0;
            short[] buf=new short[2048];
            while(id==generation && SystemClock.elapsedRealtime()<end){
                int n=rec.read(buf,0,buf.length,AudioRecord.READ_NON_BLOCKING);
                if(n<0)return "读取录音失败 · "+n;
                for(int i=0;i<n;i++)peak=Math.max(peak,Math.abs((int)buf[i]));
                total+=n;
                if(n==0)SystemClock.sleep(12);
            }
            if(total==0)return "设备已打开，但没有收到音频采样";
            if(peak==0)return "收到 "+total+" 个采样，全部静音，请检查 Windows 默认输入";
            return "收到 "+total+" 个采样 · 峰值 "+Math.round(20*Math.log10(peak/32768.0))+" dBFS";
        }finally{rec.release();}
    }
}
