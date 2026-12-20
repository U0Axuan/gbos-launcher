package main

import (
	"net/url"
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
	cmd.Stdin = strings.NewReader("__name__ = 'worker_check'\n" + workerScript() + "\nassert callable(launch_vm) and callable(migration) and callable(gpu_build) and callable(repair) and callable(clone_virgl)\n")
	if b, e := cmd.CombinedOutput(); e != nil {
		t.Fatalf("%v: %s", e, b)
	}
}

func TestSleepControls(t *testing.T) {
	root := t.TempDir()
	p := filepath.Join(root, "job")
	s := server{home: root, host: "localhost", token: "test", logDir: filepath.Join(root, "Logs")}
	s.loadConfig()
	s.home = root
	s.logfile = p
	s.busy = true
	render := func(tab string) string { return send(&s, "GET", s.host, "/test?tab="+tab, "", nil).Body.String() }
	for _, test := range []struct {
		payload string
		want    bool
	}{
		{`{"VM":true,"Frozen":false,"CanSleep":true,"PID":123}`, false},
		{`{"VM":true,"Frozen":true,"CanSleep":false,"PID":123}`, false},
		{`{"VM":true,"Frozen":true,"CanSleep":true,"PID":123}`, true},
	} {
		if err := os.WriteFile(p+".json", []byte(test.payload), 0600); err != nil {
			t.Fatal(err)
		}
		if strings.Contains(render("tasks"), `value="hibernate"`) != test.want {
			t.Fatal(test.payload)
		}
		s.power("hibernate", "123")
		data, _ := os.ReadFile(p + ".power")
		if (string(data) == "hibernate") != test.want {
			t.Fatal(test.payload, string(data))
		}
	}
	s.busy = false
	if e := os.MkdirAll(filepath.Join(root, "prepared"), 0700); e != nil {
		t.Fatal(e)
	}
	if err := os.MkdirAll(filepath.Join(root, "launcher"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "launcher", "launch_googlebook.py"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"userdata.qcow2", "userdata-virgl.qcow2", "kernel", "cmdline.txt", "initrd.gz", "base.qcow2", "vm.json"} {
		if e := os.WriteFile(filepath.Join(root, "prepared", name), nil, 0600); e != nil {
			t.Fatal(e)
		}
	}
	if !strings.Contains(render("maintenance"), "GBOS Launcher　"+currentVersion) {
		t.Fatal("version mismatch")
	}
	if !strings.Contains(render("storage"), `value="grow"`) {
		t.Fatal("no data growth")
	}
	if e := os.WriteFile(filepath.Join(root, "prepared", "userdata-virgl.sleep"), []byte("test"), 0600); e != nil {
		t.Fatal(e)
	}
	if !strings.Contains(render(""), "恢复休眠会话") {
		t.Fatal("resume not visible")
	}
}

func TestLivePowerRouting(t *testing.T) {
	s := &server{host: "localhost", token: "test", busy: true, home: t.TempDir(), logfile: filepath.Join(t.TempDir(), "log")}
	s.loadConfig()
	report := func(text string) {
		if err := os.WriteFile(s.logfile+".json", []byte(text), 0600); err != nil {
			t.Fatal(err)
		}
	}
	report(`{"VM":true,"CanShutdown":true,"CanRepair":true,"PID":403,"ADBStatus":"未连接"}`)
	action := func(act string) {
		send(s, "POST", s.host, "/test", "http://localhost", url.Values{"act": {act}, "pid": {"403"}, "power": {"yes"}})
	}
	action("adb-repair")
	result, _ := os.ReadFile(s.logfile + ".power")
	if string(result) != "adb-repair" {
		t.Fatal("repair not queued")
	}
	os.Remove(s.logfile + ".power")
	s.cfg.Offline = true
	action("adb-repair")
	if _, e := os.Stat(s.logfile + ".power"); !os.IsNotExist(e) {
		t.Fatal("offline")
	}
	s.cfg.Offline = false
	action("shutdown")
	result, _ = os.ReadFile(s.logfile + ".power")
	page := send(s, "GET", s.host, "/test?tab=tasks", "", nil)
	if string(result) != "shutdown" || !strings.Contains(page.Body.String(), "指令已提交") {
		t.Fatal("missing feedback")
	}
}
