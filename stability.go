package main

import (
	"bytes"
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"time"
)

// Hold the OS lock for the lifetime of the launcher. A stale file carries no lock.
func acquireInstance(dir string) (*os.File, error) {
	f, err := os.OpenFile(filepath.Join(dir, "launcher.lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return nil, fmt.Errorf("无法访问启动器锁文件：%w", err)
	}
	if err = lockInstance(f); err != nil {
		f.Close()
		return nil, fmt.Errorf("无法独占启动器配置。请检查已打开的窗口或浏览器标签，确认其他实例已退出后再试。%w", err)
	}
	return f, nil
}

// Exercise embedded UI and worker resources without touching the user's VM.
func selfTest() error {
	token, err := newToken()
	if err != nil {
		return err
	}
	if len(workbench) == 0 || len(workerScript()) == 0 {
		return fmt.Errorf("缺少内嵌资源")
	}
	for _, tab := range []string{"", "downloads", "maintenance", "tools", "folders", "share", "storage", "vault", "tasks", "settings"} {
		var b bytes.Buffer
		if e := page.Execute(&b, view{Path: "/" + token, Tab: tab}); e != nil {
			return e
		}
		if !bytes.Contains(b.Bytes(), []byte("GBOS Launcher")) {
			return fmt.Errorf("界面未加载")
		}
	}
	return nil
}

func probeLauncher(path, tag string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, path, "--self-test")
	cmd.Dir = filepath.Dir(path)
	hide(cmd)
	out, err := cmd.Output()
	if ctx.Err() != nil {
		return fmt.Errorf("启动自检超时")
	}
	if err != nil {
		return fmt.Errorf("启动自检失败：%w", err)
	}
	if string(bytes.TrimSpace(out)) != "GBOS-OK "+tag {
		return fmt.Errorf("自检响应与目标版本不符")
	}
	return nil
}
