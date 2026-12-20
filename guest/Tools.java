package io.gbos.companion;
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
    private InputCheck inputs;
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
        TextView state=new TextView(this);
        state.setTextSize(19);
        Runnable update=()->state.setText(HostFiles.prefs(this).contains("key")?"已配对 · 在系统文件选择器中打开「我的电脑」":"电脑文件夹 · 输入启动器显示的 8 位配对码");
        update.run();panel.addView(state);
        EditText code=new EditText(this);code.setSingleLine();code.setHint("首次使用或更换电脑时填写");
        code.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);code.setSaveEnabled(false);panel.addView(code);
        button("配对电脑",()->{
            String pin=code.getText().toString().trim();
            if(!pin.matches("[0-9]{8}")){code.setError("请输入 8 位数字");return;}
            code.setEnabled(false);
            HostFiles.pool.execute(()->{
                try{HostFiles.pair(this,pin);runOnUiThread(()->{code.setText("");update.run();});}
                catch(Exception e){runOnUiThread(()->code.setError("请检查电脑共享是否开启，或重新生成配对码"));}
                finally{runOnUiThread(()->code.setEnabled(true));}
            });
        });
        button("打开我的电脑",()->{
            if(!HostFiles.prefs(this).contains("key")){code.setError("请先配对");return;}
            try{startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*")
                .putExtra(android.provider.DocumentsContract.EXTRA_INITIAL_URI,android.provider.DocumentsContract.buildDocumentUri(HostFiles.AUTH,"pc")),71);}
            catch(ActivityNotFoundException e){Toast.makeText(this,"请从文件管理器中访问我的电脑",0).show();}
        });
        button("忘记电脑",()->{HostFiles.prefs(this).edit().clear().apply();HostFiles.changed(this);update.run();});
        TextView media=new TextView(this);
        inputs=new InputCheck(this,media);
        panel.addView(media);
        button("测试麦克风 · 3 秒",inputs::start);
        button("打开系统相机检查画面",()->{
            try{startActivity(new Intent(android.provider.MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA));}
            catch(RuntimeException e){media.setText("未找到可用的系统相机，请检查 USB 透传");}
        });
        TextView title=new TextView(this);title.setTextSize(21);title.setText("GBOS Guest Tools 0.6 · 临时互传");panel.addView(title);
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
    protected void onActivityResult(int code,int result,Intent data){
        super.onActivityResult(code,result,data);
        if(code==71&&result==RESULT_OK&&data!=null&&data.getData()!=null){
            try{startActivity(new Intent(Intent.ACTION_VIEW,data.getData()).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));}
            catch(ActivityNotFoundException e){Toast.makeText(this,"未找到可打开此文件的应用",0).show();}
        }
    }
    public void onWindowFocusChanged(boolean focus){
        super.onWindowFocusChanged(focus);
        ClipSync.focus(focus);
    }
    public void onRequestPermissionsResult(int code,String[] permissions,int[] grants){
        super.onRequestPermissionsResult(code,permissions,grants);
        if(code==InputCheck.REQUEST){
            Toast.makeText(this,grants.length>0 && grants[0]==0?"已允许，请再次点测试麦克风":"未允许录音，测试未启动",1).show();
        }
    }
    protected void onPause(){inputs.cancel();ClipSync.focus(false);super.onPause();}
    protected void onDestroy(){if(isFinishing())ClipSync.stop();super.onDestroy();}
}
