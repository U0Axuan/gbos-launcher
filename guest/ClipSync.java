package io.gbos.tools;

import android.content.*;
import android.os.*;
import android.widget.Toast;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;

// Only active while the tools window has focus or the optional input view is shown.
final class ClipSync {
    private static final Handler ui = new Handler(Looper.getMainLooper());
    private static ClipboardManager clipboard;
    private static Context app;
    private static boolean enabled, focused, keyboard, running;
    private static int generation;
    private static String pending, own, endpoint;
    private static final ClipboardManager.OnPrimaryClipChangedListener changed = () -> {
        if (!running) return;
        try {
            ClipData data = clipboard.getPrimaryClip();
            pending = null;
            if (data == null || data.getItemCount()!=1) return;
            ClipDescription description = data.getDescription();
            if (description.getExtras()!=null && description.getExtras().getBoolean("android.content.extra.IS_SENSITIVE")) return;
            CharSequence chars=data.getItemAt(0).getText();
            if (chars==null || chars.length()==0 || chars.length()>65536) return;
            String value=chars.toString();
            if (!value.equals(own) && value.getBytes(StandardCharsets.UTF_8).length<=65536) pending=value;
            own=null;
        } catch (RuntimeException denied) { stop(); }
    };
    static boolean enabled(){return enabled;}
    static void stop(){enabled=false; refresh();}
    static void start(Context context){
        app=context.getApplicationContext();
        clipboard=app.getSystemService(ClipboardManager.class);
        endpoint=Tools.endpoint;
        enabled=true;
        refresh();
    }
    static void focus(boolean active){focused=active;refresh();}
    static void keyboard(boolean active){keyboard=active;refresh();}
    private static void refresh(){
        boolean next=enabled && (focused || keyboard);
        if(next==running) return;
        running=next;
        generation++;
        pending=own=null;
        if(running){
            clipboard.addPrimaryClipChangedListener(changed);
            poll(generation);
        }else clipboard.removePrimaryClipChangedListener(changed);
    }
    private static void poll(int id){
        if(id!=generation || !running)return;
        final String target=endpoint, send=pending;
        pending=null;
        new Thread(()->{
            HttpURLConnection conn=null;
            try{
                URL url=new URL(target+"?exchange=clip");
                conn=(HttpURLConnection)url.openConnection();
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(3000);
                conn.setReadTimeout(3500);
                conn.setRequestProperty("X-GBOS-Clip","1");
                if(send!=null){
                    byte[] bytes=send.getBytes(StandardCharsets.UTF_8);
                    conn.setRequestProperty("Origin","http://"+url.getAuthority());
                    conn.setDoOutput(true);
                    conn.setFixedLengthStreamingMode(bytes.length);
                    try(OutputStream out=conn.getOutputStream()){out.write(bytes);}
                }
                int code=conn.getResponseCode();
                if(code!=200 && code!=204)throw new IOException();
                ByteArrayOutputStream buf=new ByteArrayOutputStream();
                if(code==200)try(InputStream in=conn.getInputStream()){
                    int n;byte[] chunk=new byte[4096];
                    while((n=in.read(chunk))!=-1){if(buf.size()+n>65536)throw new IOException();buf.write(chunk,0,n);}
                }
                String value=buf.toString("UTF-8");
                ui.post(()->{
                    if(!running || generation!=id)return;
                    if(!value.isEmpty() && pending==null){
                        try{
                            own=value;
                            clipboard.setPrimaryClip(ClipData.newPlainText("GBOS",value));
                        }catch(RuntimeException denied){stop();return;}
                    }
                    ui.postDelayed(()->poll(id),900);
                });
            }catch(Exception ex){
                ui.post(()->{
                    if(id!=generation)return;
                    stop();
                    Toast.makeText(app,"同步已停止，请检查临时地址并在电脑端开启同步",Toast.LENGTH_LONG).show();
                });
            }finally{if(conn!=null)conn.disconnect();}
        }).start();
    }
}
