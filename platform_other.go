//go:build !windows

package main

import (
	"fmt"
	"log"
	"os/exec"
)

func hostCheck() string       { return "非 Windows 环境：仅可测试网页界面。" }
func reportFatal(err error)   { log.Print(err) }
func openUI(url string) error { log.Print(url); return nil }
func platformCommand(action, dir string) (*exec.Cmd, error) {
	return nil, fmt.Errorf("仅在 Windows 上运行上游脚本")
}
func hide(*exec.Cmd) {}
