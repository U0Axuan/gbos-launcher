package main

import (
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestInstallFlow(t *testing.T) {
	home := t.TempDir()
	s := &server{host: "localhost", token: "test", home: home, logDir: filepath.Join(home, "Logs"), hostInfo: "WHPX 已启用"}
	s.loadConfig()
	get := func(suffix string) string { return send(s, "GET", s.host, "/test"+suffix, "", nil).Body.String() }
	if strings.Contains(get(""), `value="launch"`) {
		t.Fatal("bypassed review")
	}
	review := get("?plan=1")
	for _, want := range []string{"确认方案", "一键安装并启动", `name="trust" value="yes" required`, "Google 官方"} {
		if !strings.Contains(review, want) {
			t.Fatal(want)
		}
	}
	send(s, "POST", s.host, "/test", "", url.Values{"act": {"launch"}})
	if s.busy || !strings.Contains(s.status, "信任") {
		t.Fatal("trust check")
	}
	os.Mkdir(filepath.Join(home, "downloads"), 0700)
	os.WriteFile(filepath.Join(home, "downloads", "ruby-recovery.part"), make([]byte, 1048576), 0600)
	if !freshInstall(home) {
		t.Fatal("partial file bypassed disk warning")
	}
	s.installFault = "network"
	body := get("")
	for _, want := range []string{"下载未完成", "1.0 MiB", "继续安装并启动", "检查下载线路"} {
		if !strings.Contains(body, want) {
			t.Fatal(want)
		}
	}
	s.hostInfo = "WHPX 未启用"
	if strings.Contains(get("?plan=1"), `value="launch"`) {
		t.Fatal("blocked host")
	}
}
func TestInstallSteps(t *testing.T) {
	for i, phase := range []string{"scripts", "qemu", "image", "disk", "boot"} {
		v := view{Task: transfer{Phase: phase}}
		if v.InstallStep() != i+1 || v.Steps()[i].Class != "now" {
			t.Fatal(phase)
		}
	}
}

func TestWhpxRuntime(t *testing.T) {
	if hostBlock("WHPX 已启用 · 监控程序未运行") == "" || hostBlock("WHPX 已启用 · 监控程序运行中") != "" || hostBlock("运行状态未知") != "" {
		t.Fatal("incorrect runtime gate")
	}
	if fixFor("whpx").Tab != "tools" {
		t.Fatal("missing WHPX remedy")
	}
}
