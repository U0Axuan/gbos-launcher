package io.gbos.tools;
import android.app.Activity;
import android.content.*;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.function.Consumer;

public class Tools extends Activity {
    // Session address stays in this process and is never persisted.
    static volatile String endpoint="";
    static void exchange(Context context, String send, Consumer<String> receive) {
        String target=endpoint;
        if(target.isEmpty()){Toast.makeText(context,"请先在 Guest Tools 连接",0).show();return;}
        Handler ui=new Handler(Looper.getMainLooper());
        new Thread(()->{
            HttpURLConnection c=null;
            try {
                URL url=new URL(target+"?exchange=text");
                c=(HttpURLConnection)url.openConnection();
                c.setInstanceFollowRedirects(false);
                c.setConnectTimeout(3500);c.setReadTimeout(5000);
                if(send!=null){
                    byte[] bytes=send.getBytes(StandardCharsets.UTF_8);
                    if(bytes.length==0||bytes.length>65536)throw new IOException();
                    c.setRequestProperty("Origin","http://"+url.getAuthority());
                    c.setDoOutput(true);
                    c.setFixedLengthStreamingMode(bytes.length);
                    try(OutputStream out=c.getOutputStream()){out.write(bytes);}
                }
                if(c.getResponseCode()!=200)throw new IOException();
                ByteArrayOutputStream buf=new ByteArrayOutputStream();
                try(InputStream in=c.getInputStream()){
                    int n;byte[] chunk=new byte[4096];
                    while((n=in.read(chunk))!=-1){if(buf.size()+n>65536)throw new IOException();buf.write(chunk,0,n);}
                }
                String result=buf.toString("UTF-8");
                ui.post(()->{if(target.equals(endpoint))receive.accept(result);});
            }catch(Exception e){ui.post(()->Toast.makeText(context,"请核对地址、有效期和文字长度",1).show());}
            finally{if(c!=null)c.disconnect();}
        }).start();
    }
    private LinearLayout panel;
    private EditText address,text;
    void button(String name, Runnable fn){
        Button b=new Button(this); b.setText(name);b.setOnClickListener(v->fn.run());panel.addView(b);
    }
    protected void onCreate(Bundle saved){
        super.onCreate(saved);
        ScrollView scroll=new ScrollView(this); panel=new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);panel.setPadding(40,44,40,40);
        scroll.addView(panel);setContentView(scroll);
        TextView title=new TextView(this);title.setTextSize(21);title.setText("GBOS Guest Tools · 临时互传");panel.addView(title);
        address=new EditText(this);address.setHint("输入电脑「连接 → 临时互传」的地址");
        address.setText(endpoint);address.setSingleLine();address.setSaveEnabled(false);panel.addView(address);
        text=new EditText(this);text.setHint("在这里输入或粘贴文字");text.setMinLines(3);panel.addView(text);
        button("连接并读取电脑文字",()->{
            String s=address.getText().toString().trim();
            if(!s.matches("http://10[.]0[.]2[.]2:[0-9]{1,5}/[a-z2-7]{16}")){
                address.setError("仅支持启动器的 10.0.2.2 临时地址");return;
            }
            ClipSync.stop(); endpoint=s;exchange(this,null,value->{text.setText(value);Toast.makeText(this,"已连接",0).show();});
        });
        button("复制到 Android 剪贴板",()->getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("GBOS",text.getText())));
        button("把编辑框文字发送到电脑",()->exchange(this,text.getText().toString(),v->Toast.makeText(this,"已发送",0).show()));
        button("启用电脑输入法",()->startActivity(new Intent(android.provider.Settings.ACTION_INPUT_METHOD_SETTINGS)));
        TextView notice=new TextView(this);
        notice.setText("同步新复制的文字（64 KiB 内），图片需两端允许。工具窗口聚焦或 GBOS 键盘显示时生效，会覆盖对方剪贴板。请勿复制密码。");
        panel.addView(notice);
        CheckBox images=new CheckBox(this);
        images.setText("同时同步 PNG 图片（4 MiB 内，最多 419 万像素）");
        images.setSaveEnabled(false);
        panel.addView(images);
        button("开启本次同步",()->{
            if(endpoint.isEmpty() || !endpoint.equals(address.getText().toString().trim())){
                address.setError("请先连接电脑");return;
            }
            ClipSync.start(this,images.isChecked());
        });
        Button stop=new Button(this);
        stop.setOnClickListener(v->ClipSync.stop());
        panel.addView(stop);
        stop.post(new Runnable(){
            public void run(){
                if(isDestroyed() || isFinishing())return;
                images.setEnabled(!ClipSync.enabled());
                stop.setEnabled(ClipSync.enabled());
                stop.setText(ClipSync.enabled()?"停止同步":"同步已关闭");
                stop.postDelayed(this,700);
            }
        });
        button("断开连接",()->{ClipSync.stop();endpoint="";address.setText("");text.setText("");});
    }
    public void onWindowFocusChanged(boolean focus){
        super.onWindowFocusChanged(focus);
        ClipSync.focus(focus);
    }
    protected void onPause(){ClipSync.focus(false);super.onPause();}
    protected void onDestroy(){if(isFinishing())ClipSync.stop();super.onDestroy();}
}
