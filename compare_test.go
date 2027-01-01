package main

import (
	"encoding/csv"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCompareModes(t *testing.T) {
	a := runStats{Detailed: true, ReadySeconds: 14, MeanCPU: 20, PeakMiB: 200}
	b := a
	b.Resumed = true
	b.ReadySeconds = 25
	c := a
	c.ReadySeconds = 18
	c.MeanCPU = 21
	c.PeakMiB = 100
	v := view{RecentRuns: []runStats{a, b, c}}
	x := v.RunComparison()
	for _, part := range []string{"-4 秒", "-1.0 个百分点", "+100 MiB"} {
		if !strings.Contains(x, part) {
			t.Fatal(x)
		}
	}
	v.RecentRuns[2].TCG = true
	if !strings.Contains(v.RunComparison(), "暂无") {
		t.Fatal("mixed accelerator")
	}
	v.RecentRuns[2].TCG = false
	v.RecentRuns[2].ReadySeconds = 0
	if !strings.Contains(v.RunComparison(), "缺少") {
		t.Fatal("missing time")
	}
}
func TestHistoryPanelAndCSV(t *testing.T) {
	root := t.TempDir()
	s := server{host: "localhost", token: "test", home: root, logDir: filepath.Join(root, "logs")}
	s.loadConfig()
	for _, name := range []string{"prepared/base.qcow2", "prepared/vm.json", "prepared/kernel", "prepared/initrd.gz", "prepared/cmdline.txt", "launcher/launch_googlebook.py"} {
		p := filepath.Join(root, name)
		os.MkdirAll(filepath.Dir(p), 0700)
		if err := os.WriteFile(p, nil, 0600); err != nil {
			t.Fatal(err)
		}
	}
	c := defaultSettings()
	c.Screen = "1280x720"
	for i := 1; i <= 12; i++ {
		if err := s.recordRun(transfer{VM: true, Samples: i, Elapsed: i, Renderer: "SECRET"}, c); err != nil {
			t.Fatal(err)
		}
	}
	runs := s.recentRuns()
	if len(runs) != 10 || runs[9].Elapsed != 3 {
		t.Fatal(runs)
	}
	html := send(&s, "GET", s.host, "/test?tab=settings", "", nil).Body.String()
	if !strings.Contains(html, "data-reuse-run") || !strings.Contains(html, "performance.csv") || strings.Contains(html, "ZgotmplZ") {
		t.Fatal("missing history panel")
	}
	if send(&s, "GET", s.host, "/wrong?ui=performance.csv", "", nil).Code != 404 {
		t.Fatal("wrong route")
	}
	r := send(&s, "GET", s.host, "/test?ui=performance.csv", "", nil)
	rows, err := csv.NewReader(strings.NewReader(r.Body.String())).ReadAll()
	if err != nil || len(rows) != 11 || len(rows[0]) != 17 || rows[1][9] != "" || strings.Contains(r.Body.String(), "SECRET") {
		t.Fatal(rows, err)
	}
}
func TestOldHistory(t *testing.T) {
	var buf strings.Builder
	writeRunCSV(&buf, []runStats{{Elapsed: 20}})
	if !strings.Contains(buf.String(), "旧版记录") || !strings.HasSuffix(buf.String(), ",,,false\r\n") {
		t.Fatal(buf.String())
	}
}
