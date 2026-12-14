package main

import (
	"net"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRememberAndReconnect(t *testing.T) {
	base, pathErr := filepath.EvalSymlinks(t.TempDir())
	if pathErr != nil {
		t.Fatal(pathErr)
	}
	dir := filepath.Join(base, "共享")
	os.Mkdir(dir, 0700)
	s := &server{busy: true, host: "localhost", token: "test", logDir: filepath.Join(base, "config", "Logs"), home: filepath.Join(base, "VM"), logfile: filepath.Join(base, "progress")}
	os.MkdirAll(s.logDir, 0700)
	os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":123}`), 0600)
	post := func(act string) {
		send(s, "POST", s.host, "/test", "http://localhost", url.Values{"act": {act}, "write": {"yes"}, "remember": {"yes"}, "folder": {dir}})
	}
	defer func() { s.mu.Lock(); s.unmount(); s.mu.Unlock() }()
	post("folder-open")
	if s.mount == nil || !s.mount.Writable {
		t.Fatal(s.folderNote)
	}
	original := s.mount.snapshot()
	prefs, err := os.ReadFile(s.favoriteFile())
	if err != nil || strings.Contains(string(prefs), original.Password) || strings.Contains(string(prefs), "Writable") {
		t.Fatal("preferences")
	}
	again := &server{logDir: s.logDir, home: s.home}
	if again.favorite(dir).Path != dir || again.mount != nil {
		t.Fatal("remembered incorrectly")
	}
	again.home = filepath.Join(base, "other")
	if len(again.favorites()) != 0 {
		t.Fatal("other VM")
	}
	post("folder-close")
	ln, err := net.Listen("tcp4", strings.Replace(original.Address, "10.0.2.2", "127.0.0.1", 1))
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	post("folder-reopen")
	if s.mount == nil {
		t.Fatal(s.folderNote)
	}
	m := s.mount
	if m.Writable || m.Password == original.Password || m.Address == original.Address || !strings.Contains(s.folderNote, "端口") {
		t.Fatal("fallback")
	}
	request := func(method, password string) int {
		r := httptest.NewRequest(method, "http://"+m.Address+"/", nil)
		r.SetBasicAuth("gbos", password)
		w := httptest.NewRecorder()
		m.serve(w, r)
		return w.Code
	}
	old := m.Password
	if request("GET", "bad") != 401 || m.snapshot().Success != 0 {
		t.Fatal("unauthorized counted")
	}
	if request("GET", old) != 200 || m.snapshot().Success != 1 {
		t.Fatal("missing activity")
	}
	if !m.authorize("gbos", old) || m.rotate() {
		t.Fatal("rotated while busy")
	}
	m.finish(httptest.NewRequest("OPTIONS", "/", nil), &observedResponse{status: 200})
	if !m.rotate() || request("GET", old) != 401 || m.snapshot().Success != 0 || request("GET", m.Password) != 200 {
		t.Fatal("rotation")
	}
	post("folder-close")
	post("folder-forget")
	if len(s.favorites()) != 0 {
		t.Fatal("incorrect removal")
	}
	if _, e := os.Stat(dir); e != nil {
		t.Fatal(e)
	}
	post("folder-reopen")
	if s.mount != nil {
		t.Fatal("forgotten favorite reopened")
	}
}

func TestFavoritesLimit(t *testing.T) {
	s := server{logDir: filepath.Join(t.TempDir(), "Logs")}
	for i := 0; i < bookmarkLimit; i++ {
		if s.saveFavorite(favorite{string(rune('a' + i)), 50123}, false) != "" {
			t.Fatal("bookmark")
		}
	}
	if s.saveFavorite(favorite{"extra", 50123}, false) == "" || len(s.favorites()) != bookmarkLimit || s.favorite("a").Path == "" {
		t.Fatal("silent eviction")
	}
}
