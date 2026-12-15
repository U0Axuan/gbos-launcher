package main

import (
	"bytes"
	"golang.org/x/sys/windows"
	"os"
	"runtime"
	"testing"
	"unsafe"
)

// Only use a disposable hosted runner. Never overwrite a developer's clipboard.
func TestRunnerClipboard(t *testing.T) {
	if os.Getenv("GITHUB_ACTIONS") != "true" || os.Getenv("GBOS_TEST_CLIPBOARD") != "1" {
		t.Skip("hosted CI only")
	}
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	class, _ := windows.UTF16PtrFromString("STATIC")
	h, _, err := userUI.NewProc("CreateWindowExW").Call(0, uintptr(unsafe.Pointer(class)), 0, 0, 0, 0, 10, 10, 0, 0, 0, 0)
	if h == 0 {
		t.Fatal(err)
	}
	defer userUI.NewProc("DestroyWindow").Call(h)
	c := winClip{hwnd: h, pid: uint32(os.Getpid())}
	text := "GBOS 中文🙂\r\n第二行"
	seq, e := c.write(text)
	if seq == 0 || e != nil {
		t.Fatal("write", e)
	}
	got, n, e := c.read()
	if e != nil || got != text || seq != n {
		t.Fatal("clipboard round trip", e, seq, n, len(got))
	}

	raw, e := encodePicture(samplePic())
	if e != nil {
		t.Fatal(e)
	}
	seq, e = c.writePicture(raw, toDIB(samplePic()))
	if e != nil || seq == 0 {
		t.Fatal("image write", e)
	}
	b, after, e := c.readPicture()
	if e != nil || !bytes.Equal(b, raw) || after != seq {
		t.Fatal("image round trip", len(b), seq, after, e)
	}
	if ok, _, _ := userUI.NewProc("IsClipboardFormatAvailable").Call(8); ok == 0 {
		t.Fatal("DIB missing")
	}
}
