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
