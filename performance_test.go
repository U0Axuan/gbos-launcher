package main

import (
	"path/filepath"
	"strings"
	"testing"
)

func TestRecentRunIsolation(t *testing.T) {
	root := t.TempDir()
	s := &server{home: filepath.Join(root, "A"), logDir: filepath.Join(root, "logs")}
	c := defaultSettings()
	c.Screen = "1280x720"
	for n := 1; n <= 3; n++ {
		err := s.recordRun(transfer{VM: true, Samples: n, Elapsed: n, Renderer: "软件渲染 · SECRET", ADBAddress: "SECRET"}, c)
		if err != nil {
			t.Fatal(err)
		}
	}
	s.safeRun = true
	if err := s.recordRun(transfer{VM: true, Samples: 4}, c); err != nil {
		t.Fatal(err)
	}
	runs := s.recentRuns()
	if len(runs) != 3 || runs[0].Width != 1280 || runs[0].Height != 720 || runs[0].Elapsed != 3 || runs[1].Elapsed != 2 || !strings.Contains(runs[0].String(), "软件渲染") {
		t.Fatal(runs)
	}
	if strings.Contains(tail(s.sleepReportPath()+".runs.json"), "SECRET") {
		t.Fatal("raw telemetry")
	}
	s.home = filepath.Join(root, "B")
	if len(s.recentRuns()) != 0 {
		t.Fatal("other VM visible")
	}
}
