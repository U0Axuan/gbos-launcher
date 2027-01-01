package main

import (
	"context"
	"fmt"
	"golang.org/x/sys/windows"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

func sysbin(n string) string { return filepath.Join(os.Getenv("SystemRoot"), "System32", n) }
func shell() string          { return filepath.Join(sysbin("WindowsPowerShell"), "v1.0", "powershell.exe") }
func hide(c *exec.Cmd) {
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
}
func openUI(url string) error {
	dll := syscall.NewLazyDLL("shell32.dll")
	f := dll.NewProc("ShellExecuteW")
	verb, _ := syscall.UTF16PtrFromString("open")
	target, _ := syscall.UTF16PtrFromString(url)
	result, _, _ := f.Call(0, uintptr(unsafe.Pointer(verb)), uintptr(unsafe.Pointer(target)), 0, 0, 1)
	if result <= 32 {
		return fmt.Errorf("无法打开默认浏览器（代码 %d）", result)
	}
	return nil
}
func reportFatal(err error) {
	f := syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW")
	caption, _ := syscall.UTF16PtrFromString(title)
	msg, _ := syscall.UTF16PtrFromString(err.Error())
	f.Call(0, uintptr(unsafe.Pointer(msg)), uintptr(unsafe.Pointer(caption)), 0x10)
}

// WHvCapabilityCodeHypervisorPresent reports runtime state, unlike InstallState.
func hypervisorState() string {
	f := windows.NewLazySystemDLL("WinHvPlatform.dll").NewProc("WHvGetCapability")
	if f.Find() != nil {
		return "运行状态未知"
	}
	var present, written uint32
	hr, _, _ := f.Call(0, uintptr(unsafe.Pointer(&present)), unsafe.Sizeof(present), uintptr(unsafe.Pointer(&written)))
	if uint32(hr) != 0 || written != 4 {
		return "运行状态未知"
	}
	if present == 0 {
		return "监控程序未运行"
	}
	return "监控程序运行中"
}

func hostCheck(parent context.Context) string {
	ctx, cancel := context.WithTimeout(parent, 12*time.Second)
	defer cancel()
	p := exec.CommandContext(ctx, shell(), "-NoProfile", "-NonInteractive", "-Command",
		"$f=Get-CimInstance Win32_OptionalFeature -Filter \"Name='HypervisorPlatform'\" -ErrorAction SilentlyContinue; $m=Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue; Write-Output ([Environment]::OSVersion.Version.Build); Write-Output (\"{0:0}\" -f ($m.TotalPhysicalMemory/1GB)); if($f.InstallState -eq 1){'ON'} elseif($f.InstallState -in 2,3){'OFF'} else {'UNKNOWN'}; [Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object { $_.Name + ' (' + $_.DriverVersion + ')' }")
	hide(p)
	info := strings.Fields(string(mustOutput(p)))
	system := "系统状态未知"
	if len(info) >= 3 {
		whpx := map[string]string{"ON": "已启用", "OFF": "未启用", "UNKNOWN": "未确认"}[info[2]]
		system = fmt.Sprintf("Windows Build %s · 内存 %s GB · WHPX %s", info[0], info[1], whpx)
	}
	system += " · " + hypervisorState()
	if len(info) > 3 {
		system += " · 显卡 " + strings.Join(info[3:], " ")
	}
	py := "未找到 Python 3.11+，请检查 PATH"
	if path, err := exec.LookPath("python.exe"); err == nil && !strings.Contains(strings.ToLower(path), "\\windowsapps\\") {
		pycmd := exec.CommandContext(ctx, path, "-I", "-c", "import sys; print(sys.version.split()[0]); sys.exit(0 if sys.version_info >= (3,11) else 1)")
		hide(pycmd)
		if b, e := pycmd.Output(); e == nil {
			py = "Python " + strings.TrimSpace(string(b))
		}
	}
	return system + " · " + py
}
func mustOutput(cmd *exec.Cmd) []byte { b, _ := cmd.Output(); return b }
func platformCommand(action, dir string) (*exec.Cmd, error) {
	var cmd *exec.Cmd
	switch action {
	case "prepare":
		cmd = exec.Command(shell(), "-NoProfile", "-NonInteractive", "-File", `.\install.ps1`)
	case "start":
		cmd = exec.Command(sysbin("cmd.exe"), "/d", "/c", `.\Start-Googlebook.bat`)
	default:
		return nil, fmt.Errorf("未知操作")
	}
	cmd.Dir = dir
	hide(cmd)
	return cmd, nil
}

func localVolume(dir string) bool {
	volume := filepath.VolumeName(dir)
	if len(volume) != 2 || volume[1] != ':' {
		return false
	}
	drive, err := syscall.UTF16PtrFromString(volume + "\\")
	if err != nil {
		return false
	}
	kind, _, _ := syscall.NewLazyDLL("kernel32.dll").NewProc("GetDriveTypeW").Call(uintptr(unsafe.Pointer(drive)))
	return kind == 2 || kind == 3 || kind == 6
}

func openFeatures() error {
	cmd := exec.Command(sysbin("OptionalFeatures.exe"))
	if err := cmd.Start(); err != nil {
		return err
	}
	go cmd.Wait()
	return nil
}

func lockInstance(f *os.File) error {
	return windows.LockFileEx(windows.Handle(f.Fd()), windows.LOCKFILE_EXCLUSIVE_LOCK|windows.LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, &windows.Overlapped{})
}

func hostMemory() (uint64, uint64, uint64) {
	var mem struct {
		Length, Load                                                         uint32
		Total, Available, Commit, FreeCommit, Virtual, FreeVirtual, Extended uint64
	}
	mem.Length = uint32(unsafe.Sizeof(mem))
	ok, _, _ := windows.NewLazySystemDLL("kernel32.dll").NewProc("GlobalMemoryStatusEx").Call(uintptr(unsafe.Pointer(&mem)))
	if ok == 0 {
		return 0, 0, 0
	}
	return mem.Total, mem.Available, mem.FreeCommit
}
func memoryWarning(ram int) string {
	total, available, commit := hostMemory()
	if total == 0 {
		return ""
	}
	if commit < uint64(ram)*gib {
		return "Windows 可提交内存不足，请降低虚拟机内存或关闭其他应用。"
	}
	if available < uint64(ram)*gib {
		return "主机可用物理内存低于虚拟机分配量，可能出现卡顿。"
	}
	return ""
}

// Only report IDs used by QEMU, never device serial numbers.
func usbInventory() ([]byte, error) { return readUSBInventory("") }
func readUSBInventory(prefix string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	script := prefix + `$ErrorActionPreference='Stop'
 [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
 $all=@(Get-CimInstance Win32_PnPEntity | Where-Object { $_.Present -and $_.DeviceID -like 'USB\VID_*' })
 $dk=Get-CimInstance Win32_SystemDriver -Filter "Name='UsbDk'" -ErrorAction SilentlyContinue
 $state=if ($dk) { $dk.State } elseif (Test-Path "$env:windir\System32\drivers\UsbDk.sys") {'Unknown'} else {'Missing'}
 $devices=@($all | ForEach-Object {
   if ($_.PNPClass -in @('Camera','Image','Bluetooth') -and $_.DeviceID -match '^USB\\VID_([0-9a-f]{4})&PID_([0-9a-f]{4})') {
     $id=($Matches[1]+':'+$Matches[2]).ToUpperInvariant()
     $root='USB\VID_'+$Matches[1]+'&PID_'+$Matches[2]+'\*'
     $count=@($all | Where-Object { $_.DeviceID -like $root }).Count
     $kind=if ($_.PNPClass -eq 'Bluetooth') {'bluetoothid'} else {'cameraid'}
     [pscustomobject]@{id=$id;kind=$kind;label=$_.Name;driver=$_.Service;physical=$count}
   }
 })
 ConvertTo-Json -InputObject @{backend=$state;devices=$devices} -Compress`
	cmd := exec.CommandContext(ctx, shell(), "-NoProfile", "-NonInteractive", "-Command", script)
	hide(cmd)
	return cmd.Output()
}
