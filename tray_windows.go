package main

import (
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

const (
	trayEvent = 0x8000 + 41 + iota
	taskFinished
	shellExit
)

// NOTIFYICONDATAW. Keep the UTF-16 buffers inline for Shell_NotifyIconW.
type iconData struct {
	Size                uint32
	Window              uintptr
	ID, Flags, Callback uint32
	Icon                uintptr
	Tip                 [128]uint16
	State, Mask         uint32
	Info                [256]uint16
	Timeout             uint32
	Title               [64]uint16
	Kind                uint32
	GUID                windows.GUID
	Balloon             uintptr
}

var shellNotify = windows.NewLazySystemDLL("shell32.dll").NewProc("Shell_NotifyIconW")
var trayReady bool
var taskbarCreated uintptr
var showActivity func()
var setSuspended func(bool)

func trayCall(op uintptr, d *iconData) bool {
	d.Size = uint32(unsafe.Sizeof(*d))
	d.ID = 1
	ok, _, _ := shellNotify.Call(op, uintptr(unsafe.Pointer(d)))
	return ok != 0
}

func addTray(hwnd uintptr) {
	var instance windows.Handle
	if windows.GetModuleHandleEx(0, nil, &instance) != nil {
		return
	}
	icon, _, _ := userUI.NewProc("LoadImageW").Call(uintptr(instance), 101, 1, 0, 0, 0x8040)
	if icon == 0 {
		return
	}
	d := iconData{Window: hwnd, Flags: 7, Callback: trayEvent, Icon: icon}
	copy(d.Tip[:], syscall.StringToUTF16("GBOS Launcher · 单击打开，右键显示菜单"))
	trayReady = trayCall(0, &d)
}
func removeTray(hwnd uintptr) {
	if trayReady {
		trayCall(2, &iconData{Window: hwnd})
		trayReady = false
	}
}
func balloon(hwnd uintptr, text string, kind uint32) {
	if !trayReady {
		return
	}
	d := iconData{Window: hwnd, Flags: 16, Kind: kind}
	copy(d.Title[:], syscall.StringToUTF16("GBOS Launcher"))
	copy(d.Info[:], syscall.StringToUTF16(text))
	trayCall(1, &d)
}
func reveal(hwnd uintptr) {
	mode := uintptr(5)
	if mini, _, _ := userUI.NewProc("IsIconic").Call(hwnd); mini != 0 {
		mode = 9
	}
	showNative.Call(hwnd, mode)
	userUI.NewProc("SetForegroundWindow").Call(hwnd)
}
func hideToTray(hwnd uintptr) {
	if trayReady {
		showNative.Call(hwnd, 0)
	} else {
		showNative.Call(hwnd, 6)
	}
}
func trayMenu(hwnd uintptr) {
	menu, _, _ := userUI.NewProc("CreatePopupMenu").Call()
	if menu == 0 {
		return
	}
	defer userUI.NewProc("DestroyMenu").Call(menu)
	add := func(id, flags uintptr, label string) {
		p, _ := windows.UTF16PtrFromString(label)
		userUI.NewProc("AppendMenuW").Call(menu, flags, id, uintptr(unsafe.Pointer(p)))
	}
	add(1, 0, "打开启动器")
	add(2, 0, "查看活动")
	add(3, 0, "隐藏到托盘")
	add(0, 0x800, "")
	if runningTask() {
		add(4, 3, "任务运行中，暂不能退出")
	} else {
		add(4, 0, "退出启动器")
	}
	var pt struct{ X, Y int32 }
	userUI.NewProc("GetCursorPos").Call(uintptr(unsafe.Pointer(&pt)))
	userUI.NewProc("SetForegroundWindow").Call(hwnd)
	choice, _, _ := userUI.NewProc("TrackPopupMenu").Call(menu, 0x102, uintptr(pt.X), uintptr(pt.Y), 0, hwnd, 0)
	post := userUI.NewProc("PostMessageW")
	post.Call(hwnd, 0, 0, 0)
	switch choice {
	case 1:
		reveal(hwnd)
	case 2:
		reveal(hwnd)
		showActivity()
	case 3:
		hideToTray(hwnd)
	case 4:
		post.Call(hwnd, 0x10, 0, 0)
	}
}

func captionTheme(hwnd uintptr) {
	key, err := registry.OpenKey(registry.CURRENT_USER, `Software\Microsoft\Windows\CurrentVersion\Themes\Personalize`, registry.QUERY_VALUE)
	if err != nil {
		return
	}
	defer key.Close()
	light, _, err := key.GetIntegerValue("AppsUseLightTheme")
	if err != nil {
		return
	}
	set := windows.NewLazySystemDLL("dwmapi.dll").NewProc("DwmSetWindowAttribute")
	if set.Find() != nil {
		return
	}
	attr := func(id uintptr, value uint32) { set.Call(hwnd, id, uintptr(unsafe.Pointer(&value)), 4) }
	if light == 0 {
		attr(20, 1)
		attr(35, 0x30221a)
	} else {
		attr(20, 0)
		attr(35, 0xffffff)
	}
}

func handleShell(hwnd, msg, wp, lp uintptr) bool {
	if taskbarCreated != 0 && msg == taskbarCreated {
		trayReady = false
		addTray(hwnd)
		if !trayReady {
			reveal(hwnd)
		}
		return true
	}
	switch msg {
	case 0x112: // WM_SYSCOMMAND
		switch wp & 0xfff0 {
		case 0x1010:
			showActivity()
			return true
		case 0x1020:
			hideToTray(hwnd)
			return true
		}
	case trayEvent:
		switch lp {
		case 0x202, 0x405:
			reveal(hwnd) // Left click or notification click.
		case 0x205:
			trayMenu(hwnd)
		}
		return true
	case taskFinished:
		if active, _, _ := userUI.NewProc("GetForegroundWindow").Call(); active != hwnd {
			if wp == 0 {
				balloon(hwnd, "虚拟机任务已完成，点击打开启动器。", 1)
			} else if wp == 1 {
				balloon(hwnd, "虚拟机任务未完成，请在活动中查看原因。", 2)
			}
		}
		return true
	case shellExit:
		removeTray(hwnd)
		userUI.NewProc("DestroyWindow").Call(hwnd)
		return true
	case 0x18: // WM_SHOWWINDOW
		if setSuspended != nil {
			setSuspended(wp == 0)
		}
	case 0x5:
		if setSuspended != nil {
			setSuspended(wp == 1)
		}
	case 0x1a, 0x31a:
		captionTheme(hwnd)
	case 0x2:
		removeTray(hwnd)
	}
	return false
}

func notifyTask(failed bool) {
	code := uintptr(0)
	if failed {
		code = 1
	}
	if hwnd := launcherWindow(); hwnd != 0 {
		userUI.NewProc("PostMessageW").Call(hwnd, taskFinished, code, 0)
	}
}

// Extend the actual caption menu (Alt+Space) without replacing Windows snap,
// resize, keyboard navigation or accessibility behavior.
func captionMenu(hwnd uintptr) {
	menu, _, _ := userUI.NewProc("GetSystemMenu").Call(hwnd, 0)
	if menu == 0 {
		return
	}
	appendItem := userUI.NewProc("AppendMenuW")
	appendItem.Call(menu, 0x800, 0, 0)
	for _, item := range []struct {
		id    uintptr
		label string
	}{{0x1010, "查看活动"}, {0x1020, "隐藏到托盘"}} {
		label, _ := windows.UTF16PtrFromString(item.label)
		appendItem.Call(menu, 0, item.id, uintptr(unsafe.Pointer(label)))
	}
}
