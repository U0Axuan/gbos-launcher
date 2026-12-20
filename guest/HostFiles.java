package io.gbos.companion;

import android.content.*;
import android.database.*;
import android.net.Uri;
import android.os.*;
import android.provider.*;
import android.provider.DocumentsContract.Document;
import android.provider.DocumentsContract.Root;
import android.webkit.MimeTypeMap;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.json.*;

// One SAF root for this VM. Document ids never include a password or host path.
public final class HostFiles extends DocumentsProvider {
    static final String AUTH="io.gbos.companion.host", BASE="http://10.0.2.2:17835/";
    static final String[] DOC={Document.COLUMN_DOCUMENT_ID,Document.COLUMN_DISPLAY_NAME,
        Document.COLUMN_MIME_TYPE,Document.COLUMN_FLAGS,Document.COLUMN_SIZE,Document.COLUMN_LAST_MODIFIED};
    static final ExecutorService pool=Executors.newFixedThreadPool(4);
    static SharedPreferences prefs(Context c){return c.getSharedPreferences("host",Context.MODE_PRIVATE);}
    static void changed(Context c){
        c.getContentResolver().notifyChange(DocumentsContract.buildRootsUri(AUTH),null);
        c.getContentResolver().notifyChange(DocumentsContract.buildChildDocumentsUri(AUTH,"pc"),null);
    }
    static HttpURLConnection connect(String route,String method) throws IOException {
        HttpURLConnection h=(HttpURLConnection)new URL(BASE+route).openConnection(Proxy.NO_PROXY);
        h.setInstanceFollowRedirects(false); h.setUseCaches(false);
        h.setConnectTimeout(2500); h.setReadTimeout(15000); h.setRequestMethod(method);
        return h;
    }
    static String read(HttpURLConnection h) throws IOException {
        try(InputStream in=h.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] buf=new byte[8192]; int n;
            while((n=in.read(buf))!=-1){if(out.size()+n>8388608)throw new IOException();out.write(buf,0,n);}
            return out.toString("UTF-8").trim();
        }finally{h.disconnect();}
    }
    static void pair(Context c,String pin)throws Exception{
        HttpURLConnection h=connect("pair","POST");
        h.setRequestProperty("X-GBOS-Code",pin);
        String token=read(h);
        if(!token.matches("[a-f0-9]{48}")||!prefs(c).edit().putString("key",token).commit())throw new IOException();
        changed(c);
    }
    HttpURLConnection request(String op,String id,boolean write) throws Exception {
        String key=prefs(getContext()).getString("key","");
        if(key.isEmpty())throw new IOException();
        String nonce=read(connect("session","GET"));
        if(!nonce.matches("[a-f0-9]{48}"))throw new IOException();
        Mac mac=Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8),"HmacSHA256"));
        String code=android.util.Base64.encodeToString(mac.doFinal(nonce.getBytes(StandardCharsets.UTF_8)),android.util.Base64.NO_WRAP);
        HttpURLConnection h=connect(op+"?id="+Uri.encode(id),write?"PUT":"GET");
        h.setRequestProperty("Authorization","Bearer "+code);
        return h;
    }
    public boolean onCreate(){return true;}
    public Cursor queryRoots(String[] projection){
        MatrixCursor out=new MatrixCursor(projection!=null?projection:new String[]{Root.COLUMN_ROOT_ID,Root.COLUMN_DOCUMENT_ID,Root.COLUMN_TITLE,Root.COLUMN_FLAGS,Root.COLUMN_ICON,Root.COLUMN_MIME_TYPES});
        out.setNotificationUri(getContext().getContentResolver(),DocumentsContract.buildRootsUri(AUTH));
        if(prefs(getContext()).contains("key"))out.newRow().add(Root.COLUMN_ROOT_ID,"pc").add(Root.COLUMN_DOCUMENT_ID,"pc")
            .add(Root.COLUMN_TITLE,"我的电脑").add(Root.COLUMN_FLAGS,Root.FLAG_LOCAL_ONLY|Root.FLAG_SUPPORTS_IS_CHILD)
            .add(Root.COLUMN_ICON,android.R.drawable.ic_menu_share).add(Root.COLUMN_MIME_TYPES,"*/*");
        return out;
    }
    public boolean isChildDocument(String parent,String child){
        if(child==null||parent==null||!child.startsWith(parent+"/"))return false;
        for(String part:child.split("/",-1))if(part.equals("..")||part.equals(".")||part.isEmpty())return false;
        return true;
    }
    Cursor query(String id,String[] cols,boolean children)throws FileNotFoundException{
        MatrixCursor out=new MatrixCursor(cols==null?DOC:cols);
        try{
            JSONArray items=new JSONArray(read(request(children?"list":"stat",id,false)));
            for(int i=0;i<items.length();i++){
                JSONObject item=items.getJSONObject(i);
                String name=item.getString("name"),type=MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substring(name.lastIndexOf('.')+1).toLowerCase(Locale.ROOT));
                boolean dir=item.getBoolean("dir"),write=item.optBoolean("write");
                out.newRow().add(Document.COLUMN_DOCUMENT_ID,item.getString("id")).add(Document.COLUMN_DISPLAY_NAME,name)
                   .add(Document.COLUMN_MIME_TYPE,dir?Document.MIME_TYPE_DIR:type==null?"application/octet-stream":type)
                   .add(Document.COLUMN_FLAGS,write?(dir?Document.FLAG_DIR_SUPPORTS_CREATE:Document.FLAG_SUPPORTS_WRITE):0)
                   .add(Document.COLUMN_SIZE,dir?null:item.optLong("size")).add(Document.COLUMN_LAST_MODIFIED,item.optLong("time"));
            }
            if(children)out.setNotificationUri(getContext().getContentResolver(),DocumentsContract.buildChildDocumentsUri(AUTH,id));
            return out;
        }catch(Exception e){throw new FileNotFoundException("请在电脑上开启共享，必要时重新配对");}
    }
    public Cursor queryDocument(String id,String[] cols)throws FileNotFoundException{return query(id,cols,false);}
    public Cursor queryChildDocuments(String id,String[] cols,String sort)throws FileNotFoundException{return query(id,cols,true);}
    public String createDocument(String parent,String mime,String name)throws FileNotFoundException{
        if(name==null||name.contains("/")||name.contains("\\")||name.isEmpty())throw new FileNotFoundException();
        String id=parent+"/"+name;
        try{
            HttpURLConnection h=request(Document.MIME_TYPE_DIR.equals(mime)?"mkdir":"create",id,true);
            h.setDoOutput(true);h.setFixedLengthStreamingMode(0);h.getOutputStream().close();
            read(h);return id;
        }catch(Exception e){throw new FileNotFoundException("无法创建，请检查权限和重名文件");}
    }
    public ParcelFileDescriptor openDocument(String id,String mode,CancellationSignal cancel)throws FileNotFoundException{
        boolean write=mode.equals("w")||mode.equals("wt");
        if(!write&&!mode.equals("r"))throw new FileNotFoundException("仅支持读取或整文件保存");
        try{
            HttpURLConnection h=request("file",id,write);
            if(write){h.setDoOutput(true);h.setChunkedStreamingMode(65536);}
            else if(h.getResponseCode()!=200){h.disconnect();throw new IOException();}
            ParcelFileDescriptor[] pipe=ParcelFileDescriptor.createReliablePipe();
            ParcelFileDescriptor worker=pipe[write?0:1];
            if(cancel!=null)cancel.setOnCancelListener(h::disconnect);
            pool.execute(()->{
                try{
                    if(write){
                        InputStream in=new ParcelFileDescriptor.AutoCloseInputStream(worker);
                        OutputStream out=h.getOutputStream();copy(in,out);worker.checkError();out.close();read(h);
                    }else{
                        try(InputStream in=h.getInputStream()){copy(in,new ParcelFileDescriptor.AutoCloseOutputStream(worker));}
                    }
                    worker.close();
                }catch(Exception e){
                    try{worker.closeWithError("电脑文件传输中断");}catch(IOException ignored){}
                }finally{h.disconnect();}
            });
            return pipe[write?1:0];
        }catch(Exception e){throw new FileNotFoundException("文件无法访问");}
    }
    static void copy(InputStream in,OutputStream out)throws IOException{
        byte[] b=new byte[65536];int n;while((n=in.read(b))!=-1)out.write(b,0,n);
    }
}
