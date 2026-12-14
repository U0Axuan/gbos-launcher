package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"syscall"
	"time"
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
	windowURL = raw
	if root, e := os.UserConfigDir(); e == nil {
		windowPath = filepath.Join(root, "GBOS Launcher", "window.json")
		if data, e := os.ReadFile(windowPath); e == nil {
			var prev savedWindow
			if json.Unmarshal(data, &prev) == nil && prev.valid() {
				lastWindow = prev
			}
		}
	}
	area, dpi := desktopFrame()
	width, height := initialFrame(int(area.right-area.left), int(area.bottom-area.top), dpi)
	if lastWindow.valid() {
		// Only restore to a secondary screen that is still connected.
		rect := frameRect{int32(lastWindow.X), int32(lastWindow.Y), int32(lastWindow.X + lastWindow.W), int32(lastWindow.Y + lastWindow.H)}
		monitor, _, _ := userUI.NewProc("MonitorFromRect").Call(uintptr(unsafe.Pointer(&rect)), 0)
		var info struct {
			Size         uint32
			Bounds, Work frameRect
			Flags        uint32
		}
		info.Size = uint32(unsafe.Sizeof(info))
		if monitor != 0 {
			if ok, _, _ := userUI.NewProc("GetMonitorInfoW").Call(monitor, uintptr(unsafe.Pointer(&info))); ok != 0 {
				area = info.Work
				var x, y uint32
				get := windows.NewLazySystemDLL("shcore.dll").NewProc("GetDpiForMonitor")
				if get.Find() == nil {
					if hr, _, _ := get.Call(monitor, 0, uintptr(unsafe.Pointer(&x)), uintptr(unsafe.Pointer(&y))); hr == 0 {
						dpi = int(x)
					}
				}
			}
		}
	}
	lastWindow = lastWindow.fit(int(area.left), int(area.top), int(area.right-area.left), int(area.bottom-area.top), dpi)
	w := webview.NewWithOptions(webview.WebViewOptions{AutoFocus: true, DataPath: filepath.Join(os.Getenv("LOCALAPPDATA"), "GBOS Launcher", "WebView"), WindowOptions: webview.WindowOptions{Title: title, Width: uint(width), Height: uint(height), Center: true, IconId: 101}})
	if w == nil {
		os.Exit(2)
	}
	defer w.Destroy()
	hwnd := uintptr(w.Window())
	positionWindow.Call(hwnd, 0, uintptr(lastWindow.X), uintptr(lastWindow.Y), uintptr(lastWindow.W), uintptr(lastWindow.H), 0x14)
	if lastWindow.Maximized {
		showNative.Call(hwnd, 3)
	}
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

func desktopFrame() (frameRect, int) {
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
	return r, int(dpi)
}

func onScaleChange(hwnd, msg, wp, lp, id, data uintptr) uintptr {
	switch msg {
	case 0x0232: // WM_EXITSIZEMOVE
		rememberWindow(hwnd)
	case 0x0005: // WM_SIZE
		if wp == 2 || (wp == 0 && lastWindow.Maximized) {
			rememberWindow(hwnd)
		}
	case 0x0010: // WM_CLOSE
		rememberWindow(hwnd)
		if runningTask() {
			showNative.Call(hwnd, 6) // SW_MINIMIZE
			return 0
		}
	}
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

// The native window lives on a single locked UI thread in the --window process.
var windowURL, windowPath string
var lastWindow savedWindow
var showNative = userUI.NewProc("ShowWindow")

func rememberWindow(hwnd uintptr) {
	if windowPath == "" {
		return
	}
	if minimized, _, _ := userUI.NewProc("IsIconic").Call(hwnd); minimized != 0 {
		return
	}
	zoom, _, _ := userUI.NewProc("IsZoomed").Call(hwnd)
	state := lastWindow
	state.Maximized = zoom != 0
	if !state.Maximized {
		var r frameRect
		ok, _, _ := userUI.NewProc("GetWindowRect").Call(hwnd, uintptr(unsafe.Pointer(&r)))
		if ok == 0 {
			return
		}
		state.X, state.Y, state.W, state.H = int(r.left), int(r.top), int(r.right-r.left), int(r.bottom-r.top)
		if get := userUI.NewProc("GetDpiForWindow"); get.Find() == nil {
			d, _, _ := get.Call(hwnd)
			state.DPI = int(d)
		}
	}
	if !state.valid() {
		return
	}
	lastWindow = state
	if data, err := json.Marshal(state); err == nil {
		_ = writeSettings(windowPath, data)
	}
}

// Bound the local status check. The parent still protects a running task
// if the WebView process unexpectedly exits or the check fails.
func runningTask() bool {
	client := http.Client{Timeout: 450 * time.Millisecond, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := client.Get(windowURL + "?ui=window-state")
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	return resp.StatusCode == http.StatusConflict
}

// A second launch should bring the existing WebView back from the taskbar.
func activateExisting() bool {
	class, _ := windows.UTF16PtrFromString("webview")
	caption, _ := windows.UTF16PtrFromString(title)
	hwnd, _, _ := userUI.NewProc("FindWindowW").Call(uintptr(unsafe.Pointer(class)), uintptr(unsafe.Pointer(caption)))
	if hwnd == 0 {
		return false
	}
	if minimized, _, _ := userUI.NewProc("IsIconic").Call(hwnd); minimized != 0 {
		userUI.NewProc("ShowWindowAsync").Call(hwnd, 9) // SW_RESTORE
	}
	if ok, _, _ := userUI.NewProc("SetForegroundWindow").Call(hwnd); ok == 0 {
		userUI.NewProc("FlashWindow").Call(hwnd, 1)
	}
	return true
}
