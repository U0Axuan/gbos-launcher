package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestWorkspaceStates(t *testing.T) {
	root := t.TempDir()
	s := server{home: root, host: "localhost", token: "test", logDir: filepath.Join(root, "logs"), logfile: filepath.Join(root, "job")}
	s.loadConfig()
	s.home = root
	for _, name := range []string{"prepared/base.qcow2", "prepared/vm.json", "prepared/kernel", "prepared/initrd.gz", "prepared/cmdline.txt", "launcher/launch_googlebook.py", "prepared/base-virgl.qcow2", "prepared/userdata-virgl.qcow2", ".version"} {
		p := filepath.Join(root, name)
		os.MkdirAll(filepath.Dir(p), 0700)
		if err := os.WriteFile(p, []byte("1234567890"), 0600); err != nil {
			t.Fatal(err)
		}
	}
	for _, state := range []string{"idle", "running", "share"} {
		s.busy = state != "idle"
		tab := ""
		if state == "share" {
			tab = "share"
		}
		data, _ := json.Marshal(transfer{VM: s.busy, PID: 123, Sampled: true, Elapsed: 543, CPUPercent: 26.4, Resident: 3156, CanPower: true, ADBDirect: true, Stage: "运行中", Reads: 8.4, Writes: 2.6, Renderer: "客体报告 · VirGL"})
		os.WriteFile(s.logfile+".json", data, 0600)
		r := send(&s, "GET", s.host, "/test?tab="+tab, "", nil)
		if r.Code != 200 || strings.Contains(r.Body.String(), "ZgotmplZ") {
			t.Fatal(state)
		}
		if dir := os.Getenv("GBOS_LAYOUT_DIR"); dir != "" {
			if err := os.WriteFile(filepath.Join(dir, state+".html"), r.Body.Bytes(), 0600); err != nil {
				t.Fatal(err)
			}
		}
	}
}
