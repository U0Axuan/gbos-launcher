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
	w := webview.NewWithOptions(webview.WebViewOptions{AutoFocus: true, DataPath: filepath.Join(os.Getenv("LOCALAPPDATA"), "GBOS Launcher", "WebView"), WindowOptions: webview.WindowOptions{Title: title, Width: 1190, Height: 840, Center: true}})
	if w == nil {
		os.Exit(2)
	}
	defer w.Destroy()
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
	cmd := exec.Command(shell(), "-NoProfile", "-STA", "-Command", `[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); Add-Type -AssemblyName System.Windows.Forms; $f=New-Object System.Windows.Forms.FolderBrowserDialog; $f.Description='Select a trusted parent folder for GBOS Launcher'; if($f.ShowDialog() -eq 'OK') { [Console]::Write($f.SelectedPath) }`)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x08000000}
	b, e := cmd.Output()
	return string(b), e
}
