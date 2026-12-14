package main

import (
	"fmt"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"syscall"
	"unsafe"

	webview "github.com/jchv/go-webview2"
	"github.com/jchv/go-webview2/webviewloader"
	"golang.org/x/sys/windows"
)

func windowMain(raw string) {
	runtime.LockOSThread()
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "http" || u.Hostname() != "127.0.0.1" || u.User != nil {
		os.Exit(2)
	}
	version, err := webviewloader.GetInstalledVersion()
	if err != nil || version == "" {
		os.Exit(2)
	}
	area, width, height := desktopFrame()
	w := webview.NewWithOptions(webview.WebViewOptions{AutoFocus: true, DataPath: filepath.Join(os.Getenv("LOCALAPPDATA"), "GBOS Launcher", "WebView"), WindowOptions: webview.WindowOptions{Title: title, Width: uint(width), Height: uint(height), Center: true, IconId: 101}})
	if w == nil {
		os.Exit(2)
	}
	defer w.Destroy()
	hwnd := uintptr(w.Window())
	positionWindow.Call(hwnd, 0, uintptr(int(area.left)+(int(area.right-area.left)-width)/2), uintptr(int(area.top)+(int(area.bottom-area.top)-height)/2), uintptr(width), uintptr(height), 0x14)
	// Apply the OS-proposed outer rectangle when moving between displays.
	commonControls.NewProc("SetWindowSubclass").Call(hwnd, syscall.NewCallback(onScaleChange), 1, 0)
	w.Navigate(raw)
	w.Run()
}

func desktop(raw string, s *server, done <-chan struct{}) error {
	exe, err := os.Executable()
	if err != nil || os.Getenv("GBOS_BROWSER") == "1" {
		return openUI(raw)
	}
	cmd := exec.Command(exe, "--window", raw)
	if cmd.Start() != nil {
		return openUI(raw)
	}
	go func() {
		stopped := make(chan error, 1)
		go func() { stopped <- cmd.Wait() }()
		select {
		case <-done:
			_ = cmd.Process.Kill()
		case err := <-stopped:
			s.mu.Lock()
			busy := s.busy
			s.mu.Unlock()
			if err != nil || busy {
				if e := openUI(raw); e != nil {
					reportFatal(e)
					if !busy {
						s.exit()
					}
				}
			} else {
				s.exit()
			}
		}
	}()
	return nil
}
func freeSpace(dir string) (uint64, error) {
	p, e := syscall.UTF16PtrFromString(dir)
	if e != nil {
		return 0, e
	}
	var available uint64
	ok, _, err := syscall.NewLazyDLL("kernel32.dll").NewProc("GetDiskFreeSpaceExW").Call(uintptr(unsafe.Pointer(p)), uintptr(unsafe.Pointer(&available)), 0, 0)
	if ok == 0 {
		return 0, fmt.Errorf("无法获取磁盘空间 %w", err)
	}
	return available, nil
}
func pickFolder() (string, error) {
	cmd := exec.Command(shell(), "-NoProfile", "-STA", "-Command", `[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); Add-Type -AssemblyName System.Windows.Forms; $f=New-Object System.Windows.Forms.FolderBrowserDialog; $f.Description='选择要使用的文件夹'; if($f.ShowDialog() -eq 'OK') { [Console]::Write($f.SelectedPath) }`)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x08000000}
	b, e := cmd.Output()
	return string(b), e
}

type frameRect struct{ left, top, right, bottom int32 }

var userUI = syscall.NewLazyDLL("user32.dll")
var positionWindow = userUI.NewProc("SetWindowPos")
var commonControls = syscall.NewLazyDLL("comctl32.dll")
var nextWindowProc = commonControls.NewProc("DefSubclassProc")

func desktopFrame() (frameRect, int, int) {
	var r frameRect
	ok, _, _ := userUI.NewProc("SystemParametersInfoW").Call(0x30, 0, uintptr(unsafe.Pointer(&r)), 0) // SPI_GETWORKAREA
	if ok == 0 || r.right <= r.left || r.bottom <= r.top {
		metrics := userUI.NewProc("GetSystemMetrics")
		x, _, _ := metrics.Call(0)
		y, _, _ := metrics.Call(1)
		r = frameRect{0, 0, int32(x), int32(y) - 48}
	}
	dpi := uintptr(96)
	if get := userUI.NewProc("GetDpiForSystem"); get.Find() == nil {
		dpi, _, _ = get.Call()
	}
	w, h := initialFrame(int(r.right-r.left), int(r.bottom-r.top), int(dpi))
	return r, w, h
}

func onScaleChange(hwnd, msg, wp, lp, id, data uintptr) uintptr {
	// LPARAM carries integer values for most messages. Only WM_DPICHANGED
	// supplies a RECT. Copy it before calling back into USER32.
	var r frameRect
	if msg == 0x02e0 && lp != 0 && windows.ReadProcessMemory(windows.CurrentProcess(), lp, (*byte)(unsafe.Pointer(&r)), unsafe.Sizeof(r), nil) == nil {
		positionWindow.Call(hwnd, 0, uintptr(r.left), uintptr(r.top), uintptr(r.right-r.left), uintptr(r.bottom-r.top), 0x14)
		return 0
	}
	result, _, _ := nextWindowProc.Call(hwnd, msg, wp, lp)
	return result
}
