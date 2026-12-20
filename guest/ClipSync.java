package io.gbos.companion;

import android.content.*;
import android.os.*;
import android.net.Uri;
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
    private static volatile int generation;
    private static boolean pictures, accepted;
    private static Uri pendingImage;
    private static String pending, own, endpoint;
    private static final ClipboardManager.OnPrimaryClipChangedListener changed = () -> {
        if (!running) return;
        try {
            ClipData data = clipboard.getPrimaryClip();
            pending = null;
            pendingImage=null;
            if (data == null || data.getItemCount()!=1) return;
            ClipDescription description = data.getDescription();
            if (description.getExtras()!=null && description.getExtras().getBoolean("android.content.extra.IS_SENSITIVE")) return;
            Uri uri=data.getItemAt(0).getUri();
            if(uri!=null){
                if(accepted && "content".equals(uri.getScheme()) && !ClipImage.AUTH.equals(uri.getAuthority())
                        && description.hasMimeType("image/png"))pendingImage=uri;
                return;
            }
            CharSequence chars=data.getItemAt(0).getText();
            if (chars==null || chars.length()==0 || chars.length()>65536) return;
            String value=chars.toString();
            if (!value.equals(own) && value.getBytes(StandardCharsets.UTF_8).length<=65536) pending=value;
            own=null;
        } catch (RuntimeException denied) { stop(); }
    };
    static boolean enabled(){return enabled;}
    static void stop(){enabled=false; refresh(); ClipImage.clear();}
    static void start(Context context,boolean allowImages){
        if(enabled)return;
        pictures=allowImages;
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
        accepted=false;
        pendingImage=null;
        if(running){
            clipboard.addPrimaryClipChangedListener(changed);
            poll(generation);
        }else clipboard.removePrimaryClipChangedListener(changed);
    }
    private static void poll(int id){
        if(id!=generation || !running)return;
        final String target=endpoint, send=pending;
        final Uri image=pendingImage;
        final boolean allowImages=pictures, first=!accepted;
        pendingImage=null;
        pending=null;
        new Thread(()->{
            HttpURLConnection conn=null;
            try{
                URL url=new URL(target+"?exchange=clip");
                conn=(HttpURLConnection)url.openConnection();
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(3000);
                conn.setReadTimeout(9000);
                conn.setRequestProperty("X-GBOS-Clip","1");
                if(allowImages)conn.setRequestProperty("X-GBOS-Images","1");
                if(send!=null || image!=null){
                    byte[] bytes;
                    if(image!=null){
                        try(InputStream in=app.getContentResolver().openInputStream(image)){
                            bytes=ClipImage.read(in);
                        }catch(IOException|RuntimeException ex){
                            ui.post(()->{
                                if(id!=generation)return;
                                Toast.makeText(app,"图片已跳过，请使用 4 MiB 内的 PNG 或手动传文件",0).show();
                                ui.postDelayed(()->poll(id),900);
                            });
                            return;
                        }
                        conn.setRequestProperty("Content-Type","image/png");
                    }else bytes=send.getBytes(StandardCharsets.UTF_8);
                    if(id!=generation)return;
                    conn.setRequestProperty("Origin","http://"+url.getAuthority());
                    conn.setDoOutput(true);
                    conn.setFixedLengthStreamingMode(bytes.length);
                    try(OutputStream out=conn.getOutputStream()){out.write(bytes);}
                }
                int code=conn.getResponseCode();
                if(code!=200 && code!=204)throw new IOException();
                final boolean agreed=allowImages && "1".equals(conn.getHeaderField("X-GBOS-Images"));
                final byte[] png;
                if(code==200 && agreed && "image/png".equals(conn.getContentType())){
                    try(InputStream in=conn.getInputStream()){png=ClipImage.read(in);}
                }else png=null;
                ByteArrayOutputStream buf=new ByteArrayOutputStream();
                if(code==200 && png==null)try(InputStream in=conn.getInputStream()){
                    int n;byte[] chunk=new byte[4096];
                    while((n=in.read(chunk))!=-1){if(buf.size()+n>65536)throw new IOException();buf.write(chunk,0,n);}
                }
                String value=buf.toString("UTF-8");
                ui.post(()->{
                    if(!running || generation!=id)return;
                    accepted=agreed;
                    if(first && allowImages && !agreed){
                        pictures=false;
                        Toast.makeText(app,"电脑仅允许文字同步，图片已关闭",Toast.LENGTH_LONG).show();
                    }
                    if(png!=null && pending==null && pendingImage==null){
                        try{clipboard.setPrimaryClip(ClipImage.publish(png));}
                        catch(RuntimeException denied){stop();return;}
                    }else if(!value.isEmpty() && pending==null && pendingImage==null){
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
