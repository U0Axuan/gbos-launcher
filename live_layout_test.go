package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestLiveLayout(t *testing.T) {
	root := t.TempDir()
	s := server{home: root, host: "localhost", token: "test", logDir: filepath.Join(root, "Logs"), logfile: filepath.Join(root, "download")}
	s.loadConfig()
	s.home = root
	for i, state := range []transfer{
		{},
		{Active: true, Source: "CDN", Stage: "下载", Phase: "image"},
		{Active: true, Source: strings.Repeat("镜像线路", 15), Stage: "正在下载", Phase: "image", Total: 8000 << 20, Done: 800 << 20, Speed: 1},
		{Active: true, Source: "CDN", RouteNote: "网络切换", Stage: "暂停", Phase: "image", Total: 8000 << 20, Done: 800 << 20, Paused: true},
		{Active: true, Source: "CDN", Stage: "下载", Phase: "qemu", Total: 8000 << 20, Done: 7999 << 20, Speed: 109.78},
		{Migration: true, Source: "复制", Total: 100, Done: 99},
		{Stage: "校验中"},
	} {
		s.busy = i > 0
		data, _ := json.Marshal(state)
		if err := os.WriteFile(s.logfile+".json", data, 0600); err != nil {
			t.Fatal(err)
		}
		r := send(&s, "GET", s.host, "/test", "", nil)
		if r.Code != 200 || (i > 0 && strings.Count(r.Body.String(), "<progress") != 2) {
			t.Fatalf("state %d, status %d", i, r.Code)
		}
		if dir := os.Getenv("GBOS_LAYOUT_DIR"); dir != "" {
			if err := os.WriteFile(filepath.Join(dir, string(rune('0'+i))+".html"), r.Body.Bytes(), 0600); err != nil {
				t.Fatal(err)
			}
		}
	}
}
