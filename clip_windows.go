package main

import (
	"golang.org/x/sys/windows"
	"runtime"
	"sync/atomic"
	"syscall"
	"unsafe"
)

var clipPID atomic.Uint32

type winClip struct {
	hwnd uintptr
	pid  uint32
}

var clipKernel = syscall.NewLazyDLL("kernel32.dll")
var copyMemory = clipKernel.NewProc("RtlMoveMemory")
var clipSeq = userUI.NewProc("GetClipboardSequenceNumber")

const unicodeFormat = 13

func desktopClipboard() textClipboard {
	hwnd := launcherWindow()
	var pid uint32
	userUI.NewProc("GetWindowThreadProcessId").Call(hwnd, uintptr(unsafe.Pointer(&pid)))
	if hwnd == 0 || pid == 0 || pid != clipPID.Load() {
		return nil
	}
	return winClip{hwnd: hwnd, pid: pid}
}
func (c winClip) sequence() uint32 {
	n, _, _ := clipSeq.Call()
	return uint32(n)
}
func (c winClip) open() bool {
	var pid uint32
	userUI.NewProc("GetWindowThreadProcessId").Call(c.hwnd, uintptr(unsafe.Pointer(&pid)))
	if pid == 0 || pid != c.pid {
		return false
	}
	r, _, _ := userUI.NewProc("OpenClipboard").Call(c.hwnd)
	return r != 0
}
func clipFormat(name string) uintptr {
	p, _ := windows.UTF16PtrFromString(name)
	f, _, _ := userUI.NewProc("RegisterClipboardFormatW").Call(uintptr(unsafe.Pointer(p)))
	return f
}
func (c winClip) read() (string, uint32, error) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	if !c.open() {
		return "", 0, errClip
	}
	defer userUI.NewProc("CloseClipboard").Call()
	seq := c.sequence()
	if clipPrivate() {
		return "", seq, nil
	}
	h, _, _ := userUI.NewProc("GetClipboardData").Call(unicodeFormat)
	if h == 0 {
		return "", seq, nil
	}
	size, _, _ := clipKernel.NewProc("GlobalSize").Call(h)
	if size < 2 || size > 2*(65536+1) {
		return "", seq, nil
	}
	p, _, _ := clipKernel.NewProc("GlobalLock").Call(h)
	if p == 0 {
		return "", 0, errClip
	}
	defer clipKernel.NewProc("GlobalUnlock").Call(h)
	buf := make([]uint16, size/2)
	copyMemory.Call(uintptr(unsafe.Pointer(&buf[0])), p, uintptr(len(buf)*2))
	return windows.UTF16ToString(buf), seq, nil
}
func (c winClip) write(text string) (seq uint32, err error) {
	buf, e := windows.UTF16FromString(text)
	if e != nil {
		return 0, e
	}
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	size := uintptr(2 * len(buf))
	h, _, _ := clipKernel.NewProc("GlobalAlloc").Call(2, size)
	if h == 0 {
		return 0, errClip
	}
	defer func() {
		if h != 0 {
			clipKernel.NewProc("GlobalFree").Call(h)
		}
	}()
	p, _, _ := clipKernel.NewProc("GlobalLock").Call(h)
	if p == 0 {
		return 0, errClip
	}
	copyMemory.Call(p, uintptr(unsafe.Pointer(&buf[0])), size)
	clipKernel.NewProc("GlobalUnlock").Call(h)
	if !c.open() {
		return 0, errClip
	}
	// Windows publishes additional synthesized formats at CloseClipboard.
	// Sample only after close or the next poll echoes this same write.
	defer func() {
		if ok, _, _ := userUI.NewProc("CloseClipboard").Call(); ok == 0 {
			err = errClip
		}
		if err == nil {
			seq = c.sequence()
		}
	}()
	if ok, _, _ := userUI.NewProc("EmptyClipboard").Call(); ok == 0 {
		return 0, errClip
	}
	if ok, _, _ := userUI.NewProc("SetClipboardData").Call(unicodeFormat, h); ok == 0 {
		return 0, errClip
	}
	h = 0
	return 0, nil
}

func pictureBytes() (raw []byte, isPNG bool) {
	oversized := false
	for _, format := range []uintptr{clipFormat("PNG"), 8} {
		if format == 0 {
			continue
		}
		h, _, _ := userUI.NewProc("GetClipboardData").Call(format)
		if h == 0 {
			continue
		}
		max := uintptr(pixelLimit*4 + 128)
		if format != 8 {
			max = imageLimit + 16
		}
		n, _, _ := clipKernel.NewProc("GlobalSize").Call(h)
		if n == 0 || n > max {
			oversized = true
			continue
		}
		p, _, _ := clipKernel.NewProc("GlobalLock").Call(h)
		if p == 0 {
			continue
		}
		data := make([]byte, n)
		copyMemory.Call(uintptr(unsafe.Pointer(&data[0])), p, n)
		clipKernel.NewProc("GlobalUnlock").Call(h)
		return data, format != 8
	}
	return nil, oversized
}
func (c winClip) readPicture() ([]byte, uint32, error) {
	runtime.LockOSThread()
	if !c.open() {
		runtime.UnlockOSThread()
		return nil, 0, errClip
	}
	seq := c.sequence()
	var raw []byte
	var encoded bool
	if !clipPrivate() {
		raw, encoded = pictureBytes()
	}
	userUI.NewProc("CloseClipboard").Call()
	runtime.UnlockOSThread()
	if raw == nil && encoded {
		return nil, seq, errPicture
	}
	if raw == nil {
		return nil, seq, nil
	}
	if encoded {
		if len(raw) > imageLimit {
			raw = raw[:imageLimit]
		}
		img, e := decodePicture(raw)
		if e != nil {
			return nil, seq, errPicture
		}
		b, err := encodePicture(img)
		if err != nil {
			return nil, seq, errPicture
		}
		return b, seq, nil
	}
	img, e := fromDIB(raw)
	if e != nil {
		return nil, seq, errPicture
	}
	b, err := encodePicture(img)
	if err != nil {
		return nil, seq, errPicture
	}
	return b, seq, nil
}
func clipPrivate() bool {
	for _, name := range []string{"ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory"} {
		f := clipFormat(name)
		if found, _, _ := userUI.NewProc("IsClipboardFormatAvailable").Call(f); found != 0 || f == 0 {
			return true
		}
	}
	return false
}
func allocateClip(block []byte) uintptr {
	if len(block) == 0 {
		return 0
	}
	h, _, _ := clipKernel.NewProc("GlobalAlloc").Call(0x42, uintptr(len(block)))
	if h == 0 {
		return 0
	}
	p, _, _ := clipKernel.NewProc("GlobalLock").Call(h)
	if p == 0 {
		clipKernel.NewProc("GlobalFree").Call(h)
		return 0
	}
	copyMemory.Call(p, uintptr(unsafe.Pointer(&block[0])), uintptr(len(block)))
	clipKernel.NewProc("GlobalUnlock").Call(h)
	return h
}
func (c winClip) writePicture(data, dib []byte) (uint32, error) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	pngFormat := clipFormat("PNG")
	if pngFormat == 0 {
		return 0, errClip
	}
	blocks := [2]uintptr{allocateClip(data), allocateClip(dib)}
	defer func() {
		for _, h := range blocks {
			if h != 0 {
				clipKernel.NewProc("GlobalFree").Call(h)
			}
		}
	}()
	if blocks[0] == 0 || blocks[1] == 0 || !c.open() {
		return 0, errClip
	}
	if ok, _, _ := userUI.NewProc("EmptyClipboard").Call(); ok != 0 {
		for i, format := range []uintptr{pngFormat, 8} {
			if h, _, _ := userUI.NewProc("SetClipboardData").Call(format, blocks[i]); h != 0 {
				blocks[i] = 0
			}
		}
	}
	if ok, _, _ := userUI.NewProc("CloseClipboard").Call(); ok == 0 || blocks[0] != 0 && blocks[1] != 0 {
		return 0, errClip
	}
	return c.sequence(), nil
}
