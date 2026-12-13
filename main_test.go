package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func fixture(t *testing.T, names ...string) string {
	t.Helper()
	d := t.TempDir()
	for _, n := range names {
		p := filepath.Join(d, filepath.FromSlash(n))
		if e := os.MkdirAll(filepath.Dir(p), 0700); e != nil {
			t.Fatal(e)
		}
		if e := os.WriteFile(p, []byte("fixture"), 0600); e != nil {
			t.Fatal(e)
		}
	}
	return d
}
func send(s *server, method, host, path, origin string, f url.Values) *httptest.ResponseRecorder {
	q := httptest.NewRequest(method, "http://"+host+path, strings.NewReader(f.Encode()))
	q.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	if origin != "" {
		q.Header.Set("Origin", origin)
	}
	w := httptest.NewRecorder()
	s.serve(w, q)
	return w
}
func TestUIAndGuards(t *testing.T) {
	s := &server{host: "127.0.0.1:123", token: "abc", logDir: t.TempDir(), hostInfo: "fixture", command: func(string, string) (*exec.Cmd, error) { t.Fatal("unexpected run"); return nil, nil }}
	for _, a := range []struct {
		m, h, p, o string
		code       int
	}{
		{"GET", s.host, "/abc", "", 200}, {"GET", "evil.example", "/abc", "", 404},
		{"GET", s.host, "/wrong", "", 404}, {"POST", s.host, "/abc", "https://evil.example", 403},
		{"PUT", s.host, "/abc", "", 405}, {"POST", s.host, "/abc", "", 303},
	} {
		w := send(s, a.m, a.h, a.p, a.o, url.Values{"act": {"prepare"}})
		if w.Code != a.code {
			t.Fatalf("%+v: %d", a, w.Code)
		}
		if a.code == 200 && !strings.Contains(w.Body.String(), "GBOS Launcher") {
			t.Fatal("missing UI")
		}
	}
}
func TestPrepareStartAndExit(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("test fixture subprocess uses sh")
	}
	d := fixture(t, upstreamFiles...)
	s := &server{host: "127.0.0.1:123", token: "abc", logDir: t.TempDir(), command: func(n, dir string) (*exec.Cmd, error) {
		c := exec.Command("sh", "-c", "mkdir -p prepared; touch prepared/base.qcow2 prepared/vm.json; printf fixture-log")
		c.Dir = dir
		return c, nil
	}}
	send(s, "POST", s.host, "/abc", "", url.Values{"act": {"choose"}, "folder": {d}})
	if s.dir != d {
		t.Fatal("project directory not selected")
	}
	send(s, "POST", s.host, "/abc", "", url.Values{"act": {"start"}, "review": {"yes"}})
	if !strings.Contains(s.status, "没有检测到") {
		t.Fatal(s.status)
	}
	send(s, "POST", s.host, "/abc", "", url.Values{"act": {"prepare"}, "review": {"yes"}})
	for i := 0; i < 100; i++ {
		s.mu.Lock()
		busy := s.busy
		s.mu.Unlock()
		if !busy {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	if !prepared(d) {
		t.Fatal("fake image not prepared")
	}
	res := send(s, "GET", s.host, "/abc", "", nil).Result()
	defer res.Body.Close()
	b, _ := io.ReadAll(res.Body)
	if res.StatusCode != http.StatusOK || !strings.Contains(string(b), "fixture-log") || !strings.Contains(string(b), "虚拟磁盘已准备完成") {
		t.Fatalf("missing state/log: HTTP %d", res.StatusCode)
	}
}
