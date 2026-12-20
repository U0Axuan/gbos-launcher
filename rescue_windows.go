package main

import (
	_ "embed"
	"os/exec"
	"syscall"
)

//go:embed rescue.ps1
var rescueScript string

func rescue() error {
	cmd := exec.Command(shell(), "-NoProfile", "-Command", rescueScript)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x10}
	return cmd.Run()
}
