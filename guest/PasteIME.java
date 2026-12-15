package io.gbos.tools;
import android.inputmethodservice.InputMethodService;
import android.view.View;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputMethodManager;
import android.widget.*;
public class PasteIME extends InputMethodService {
    public boolean onEvaluateInputViewShown(){return true;}
    public View onCreateInputView(){
        LinearLayout row=new LinearLayout(this);
        Button paste=new Button(this);paste.setText("插入电脑发送的文字");
        paste.setOnClickListener(v->{
            InputConnection field=getCurrentInputConnection();
            Tools.exchange(this,null,text->{
                if(field!=null && field==getCurrentInputConnection() && isInputViewShown() && !text.isEmpty())field.commitText(text,1);
            });
        });
        Button change=new Button(this);change.setText("切换输入法");
        change.setOnClickListener(v->getSystemService(InputMethodManager.class).showInputMethodPicker());
        row.addView(paste);row.addView(change);return row;
    }
}
