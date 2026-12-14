package main

import (
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestFolderShare(t *testing.T) {
	base, pathErr := filepath.EvalSymlinks(t.TempDir())
	if pathErr != nil {
		t.Fatal(pathErr)
	}
	dir := filepath.Join(base, "资料")
	os.Mkdir(dir, 0700)
	file := filepath.Join(dir, "hello.txt")
	os.WriteFile(file, []byte("original"), 0600)
	s := &server{host: "127.0.0.1:1234", token: "test", busy: true, home: filepath.Join(base, "data", "VM"), logDir: filepath.Join(base, "data", "Logs"), logfile: filepath.Join(base, "log")}
	progress := func(pid string) { os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":`+pid+`}`), 0600) }
	if s.mountFolder(dir, false) == "" {
		t.Fatal("no VM")
	}
	progress("123")
	for _, bad := range []string{base, "relative", s.home, filepath.VolumeName(base) + string(os.PathSeparator)} {
		if s.mountFolder(bad, false) == "" {
			t.Fatal("accepted", bad)
		}
	}
	defer func() { s.mu.Lock(); s.unmount(); s.mu.Unlock() }()
	start := func(write string) *folderShare {
		send(s, "POST", s.host, "/test", "http://"+s.host, url.Values{"act": {"folder-open"}, "folder": {dir}, "write": {write}})
		s.mu.Lock()
		defer s.mu.Unlock()
		if s.mount == nil {
			t.Fatal(s.folderNote)
		}
		return s.mount
	}
	m := start("")
	client := http.Client{Timeout: 3 * time.Second, Transport: &http.Transport{DisableKeepAlives: true}}
	req := func(method, p, body string) *http.Request {
		r, e := http.NewRequest(method, "http://"+m.listener.Addr().String()+p, strings.NewReader(body))
		if e != nil {
			t.Fatal(e)
		}
		r.Host = m.Address
		r.SetBasicAuth("gbos", m.Password)
		return r
	}
	check := func(r *http.Request, code int) string {
		resp, e := client.Do(r)
		if e != nil {
			t.Fatal(e)
		}
		defer resp.Body.Close()
		data, _ := io.ReadAll(resp.Body)
		if resp.StatusCode != code {
			t.Fatalf("%s %s got %d want %d %s", r.Method, r.URL.Path, resp.StatusCode, code, data)
		}
		return string(data)
	}
	bad := req("GET", "/", "")
	bad.Header.Del("Authorization")
	check(bad, 401)
	bad = req("GET", "/", "")
	bad.Host = "example.org"
	check(bad, 403)
	if !strings.Contains(check(req("PROPFIND", "/", ""), 207), "hello.txt") {
		t.Fatal("missing listing")
	}
	if check(req("GET", "/hello.txt", ""), 200) != "original" {
		t.Fatal("read failed")
	}
	check(req("GET", "/%2e%2e/log", ""), 403)
	if os.Symlink(s.logfile+".json", filepath.Join(dir, "link")) == nil {
		check(req("GET", "/link", ""), 403)
	}
	for _, method := range []string{"DELETE", "PUT", "MKCOL", "MOVE"} {
		check(req(method, "/hello.txt", ""), 403)
	}
	old := req("GET", "/", "")
	send(s, "POST", s.host, "/test", "http://"+s.host, url.Values{"act": {"folder-close"}})
	if resp, e := client.Do(old); e == nil {
		resp.Body.Close()
		t.Fatal("listener still open")
	}
	prev := m.Password
	m = start("yes")
	if m.Password == prev {
		t.Fatal("reused password")
	}
	check(req("MKCOL", "/sub", ""), 201)
	check(req("PUT", "/sub/new.txt", "abc"), 201)
	check(req("PUT", "/hello.txt", "edited"), 204)
	partial := req("PUT", "/hello.txt", "partial")
	partial.ContentLength = 99
	w := httptest.NewRecorder()
	m.serve(w, partial)
	if w.Code != 400 {
		t.Fatal("partial accepted")
	}
	if data, _ := os.ReadFile(file); string(data) != "edited" {
		t.Fatal("lost original")
	}
	// Drop a live socket after the handler has started writing the temporary file.
	conn, err := net.DialTimeout("tcp", m.listener.Addr().String(), 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	auth := req("PUT", "/hello.txt", "").Header.Get("Authorization")
	if _, err = fmt.Fprintf(conn, "PUT /hello.txt HTTP/1.1\r\nHost: %s\r\nAuthorization: %s\r\nContent-Length: 9999\r\n\r\npartial", m.Address, auth); err != nil {
		t.Fatal(err)
	}
	waitTemp := func(want bool) {
		t.Helper()
		until := time.Now().Add(3 * time.Second)
		for {
			entries, e := os.ReadDir(dir)
			if e != nil {
				t.Fatal(e)
			}
			found := false
			for _, entry := range entries {
				if strings.HasPrefix(entry.Name(), ".gbos-upload-") {
					found = true
				}
			}
			if found == want {
				return
			}
			if time.Now().After(until) {
				t.Fatalf("temporary upload present=%t", found)
			}
			time.Sleep(5 * time.Millisecond)
		}
	}
	waitTemp(true)
	conn.Close()
	waitTemp(false)
	if check(req("GET", "/hello.txt", ""), 200) != "edited" {
		t.Fatal("truncated after disconnect")
	}
	check(req("PUT", "/hello.txt", "retried"), 204)
	if check(req("GET", "/hello.txt", ""), 200) != "retried" {
		t.Fatal("retry failed")
	}
	move := req("MOVE", "/sub/new.txt", "")
	move.Header.Set("Destination", "http://"+m.Address+"/sub/renamed.txt")
	check(move, 201)
	check(req("DELETE", "/sub/renamed.txt", ""), 204)
	check(req("DELETE", "/sub", ""), 204)
	check(req("DELETE", "/", ""), 403)
	progress("456")
	check(req("GET", "/", ""), 410)
}
