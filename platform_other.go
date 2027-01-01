//go:build !windows

package main

import (
	"context"
	"fmt"
	"log"
	"os"
	"os/exec"
	"syscall"
)

func hostCheck(context.Context) string { return "非 Windows 环境：仅可测试网页界面。" }
func reportFatal(err error)            { log.Print(err) }
func openUI(url string) error          { log.Print(url); return nil }
func platformCommand(action, dir string) (*exec.Cmd, error) {
	return nil, fmt.Errorf("仅在 Windows 上运行上游脚本")
}
func hide(*exec.Cmd)                                            {}
func desktop(raw string, s *server, done <-chan struct{}) error { return openUI(raw) }
func windowMain(raw string)                                     {}
func freeSpace(dir string) (uint64, error)                      { return 0, fmt.Errorf("仅 Windows 可用") }
func pickFolder() (string, error)                               { return "", fmt.Errorf("仅 Windows 可用") }
func localVolume(dir string) bool                               { return true }
func openFeatures() error                                       { return fmt.Errorf("仅 Windows 可用") }

func lockInstance(f *os.File) error {
	return syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB)
}
func activateExisting() bool { return false }
func notifyTask(bool)        {}
func hostResolution(full bool) string {
	if full {
		return fitGuest(1280, 720, 96, true)
	}
	return fitGuest(1280, 680, 96, false)
}
func memoryWarning(ram int) string { return "" }

func pickImage() (string, error)      { return pickFolder() }
func desktopClipboard() textClipboard { return nil }
func rescue() error                   { return fmt.Errorf("仅 Windows 可用") }
func usbInventory() ([]byte, error)   { return nil, fmt.Errorf("仅 Windows 支持") }

func hostMemory() (uint64, uint64, uint64) { return 0, 0, 0 }
