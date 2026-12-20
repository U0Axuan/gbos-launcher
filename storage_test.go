package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestSwitchAndRestore(t *testing.T) {
	root := t.TempDir()
	old := fixture(t, "prepared/userdata.qcow2", ".version", "install.ps1", "launcher/launch_googlebook.py")
	s := &server{home: old, logDir: filepath.Join(root, "Logs")}
	s.restoreLocation()
	s.changeLocation("relative")
	if s.home != old {
		t.Fatal("relative path accepted")
	}
	base := filepath.Join(root, "new vm")
	s.changeLocation(base)
	if s.home != filepath.Join(base, "GBOS Launcher", "VM") {
		t.Fatal(s.status)
	}
	restored := &server{home: old, logDir: s.logDir}
	restored.restoreLocation()
	if s.home != restored.home {
		t.Fatal("lost selection")
	}
	restored.changeLocation("")
	if restored.home != old || !filesExist(old, "prepared/userdata.qcow2") {
		t.Fatal("lost old disk")
	}
	clash := fixture(t, "GBOS Launcher/VM/file")
	restored.changeLocation(clash)
	if restored.home != old {
		t.Fatal("unrelated folder accepted")
	}
}
func TestSpaceAndReport(t *testing.T) {
	if diskWarning(39*gib, true) == "" || diskWarning(40*gib, true) != "" || diskWarning(9*gib, false) != "" {
		t.Fatal("space warning")
	}
	d := t.TempDir()
	s := &server{home: d, logDir: d, hostInfo: "Windows Build 19045", cfg: settings{Mirror: "https://example.org/private-key"}}
	s.diagnose()
	b, e := os.ReadFile(s.report)
	if e != nil || strings.Contains(string(b), "private-key") || strings.Contains(string(b), filepath.Base(d)) {
		t.Fatal(s.status)
	}
}

func TestRuntimeReport(t *testing.T) {
	d := filepath.Join(fixture(t, "VM/qemu-20261218/qemu-img.exe", "VM/prepared/.unclean"), "VM")
	s := &server{home: d, logDir: d, hostInfo: "未找到 Python", installFault: "image_tool"}
	if err := os.MkdirAll(filepath.Dir(portable(d)), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(portable(d), nil, 0600); err != nil {
		t.Fatal(err)
	}
	s.diagnose()
	b, err := os.ReadFile(s.report)
	if err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"便携 Python", "image_tool", `"disk_check_pending": true`, `"qemu_img_local": true`} {
		if !strings.Contains(string(b), key) {
			t.Fatalf("%s missing in %s", key, b)
		}
	}
}

func TestSleepReportIsolation(t *testing.T) {
	root := t.TempDir()
	s := &server{home: filepath.Join(root, "VM"), logDir: filepath.Join(root, "logs")}
	if err := writeSettings(s.sleepReportPath(), []byte("WHPX · 保存快照")); err != nil {
		t.Fatal(err)
	}
	v := view{}
	s.storage(&v)
	if v.LastSleepProbe != "WHPX · 保存快照" {
		t.Fatal(v.LastSleepProbe)
	}
	s.home = filepath.Join(root, "Other")
	s.storage(&v)
	if v.LastSleepProbe != "" {
		t.Fatal("cross VM report")
	}
}
