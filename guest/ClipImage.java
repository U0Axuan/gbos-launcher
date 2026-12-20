package io.gbos.companion;

import android.content.*;
import android.database.*;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.*;
import android.provider.OpenableColumns;
import java.io.*;
import java.util.UUID;

// Only the latest picture is available via a read-only, per-item clipboard grant.
public final class ClipImage extends ContentProvider {
    static final String AUTH="io.gbos.companion.clip";
    static final int MAX=4*1024*1024;
    private static Uri current;
    private static byte[] content;
    private static long expiry;
    static synchronized void clear(){
        current=null;
        content=null;
    }
    static synchronized ClipData publish(byte[] png){
        final Uri item=Uri.parse("content://"+AUTH+"/"+UUID.randomUUID()+".png");
        current=item;
        content=png;
        expiry=SystemClock.elapsedRealtime()+600000;
        new Handler(Looper.getMainLooper()).postDelayed(()->{
            synchronized(ClipImage.class){if(item.equals(current))clear();}
        },600000);
        return new ClipData("GBOS",new String[]{"image/png"},new ClipData.Item(item));
    }
    static byte[] read(InputStream in) throws IOException {
        if(in==null)throw new IOException();
        ByteArrayOutputStream buf=new ByteArrayOutputStream();
        byte[] block=new byte[16384];
        int n;
        while((n=in.read(block))!=-1){
            if(buf.size()+n>MAX)throw new IOException();
            buf.write(block,0,n);
        }
        byte[] bytes=buf.toByteArray();
        BitmapFactory.Options opts=new BitmapFactory.Options();
        opts.inJustDecodeBounds=true;
        BitmapFactory.decodeByteArray(bytes,0,bytes.length,opts);
        if(!"image/png".equals(opts.outMimeType) || opts.outWidth<1 || opts.outHeight<1 ||
            opts.outWidth>4096 || opts.outHeight>4096 || (long)opts.outWidth*opts.outHeight>4194304)throw new IOException();
        return bytes;
    }
    private static synchronized byte[] get(Uri uri){
        return uri.equals(current) && SystemClock.elapsedRealtime()<expiry ? content : null;
    }
    public boolean onCreate(){return true;}
    public String getType(Uri uri){return get(uri)==null?null:"image/png";}
    public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
        byte[] data=get(uri);
        if(data==null || !"r".equals(mode))throw new FileNotFoundException();
        return openPipeHelper(uri,"image/png",null,data,(fd,u,m,o,b)->{
            try(OutputStream out=new ParcelFileDescriptor.AutoCloseOutputStream(fd)){out.write(b);}
            catch(IOException ignored){}
        });
    }
    public Cursor query(Uri uri,String[] cols,String where,String[] args,String order){
        byte[] data=get(uri);
        if(data==null)return null;
        if(cols==null)cols=new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE};
        MatrixCursor result=new MatrixCursor(cols);
        MatrixCursor.RowBuilder row=result.newRow();
        for(String col:cols){
            if(OpenableColumns.DISPLAY_NAME.equals(col))row.add("GBOS.png");
            else if(OpenableColumns.SIZE.equals(col))row.add(data.length);
            else row.add(null);
        }
        return result;
    }
    public Uri insert(Uri u,ContentValues c){throw new UnsupportedOperationException();}
    public int update(Uri u,ContentValues c,String s,String[] a){throw new UnsupportedOperationException();}
    public int delete(Uri u,String s,String[] a){throw new UnsupportedOperationException();}
}
