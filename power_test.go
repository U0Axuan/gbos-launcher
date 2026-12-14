package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestPowerSelection(t *testing.T) {
	p := filepath.Join(t.TempDir(), "job")
	s := &server{busy: true, logfile: p}
	os.WriteFile(p+".json", []byte(`{"VM":true,"CanPower":true,"PID":123}`), 0600)
	s.power("restart", "120")
	s.power("quit", "123")
	if _, e := os.Stat(p + ".power"); !os.IsNotExist(e) {
		t.Fatal("unsafe control")
	}
	s.power("shutdown", "123")
	b, _ := os.ReadFile(p + ".power")
	if string(b) != "shutdown" {
		t.Fatal("missing shutdown")
	}
	if strings.Contains(workerScript(), "from vmops import") || !strings.Contains(workerScript(), "def monitor(") {
		t.Fatal("missing embedded worker")
	}
}

func TestEmbeddedPython(t *testing.T) {
	python, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not on PATH")
	}
	cmd := exec.Command(python, "-I", "-X", "utf8", "-u", "-")
	cmd.Stdin = strings.NewReader("__name__ = 'worker_check'\n" + workerScript() + "\nassert callable(launch_vm) and callable(migration) and callable(gpu_build)\n")
	if b, e := cmd.CombinedOutput(); e != nil {
		t.Fatalf("%v: %s", e, b)
	}
}
