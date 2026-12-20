package main

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestHostFilesLifecycle(t *testing.T) {
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	user := filepath.Join(base, "user")
	os.Mkdir(user, 0700)
	t.Setenv("HOME", user)
	t.Setenv("USERPROFILE", user)
	s := &server{cfg: defaultSettings(), busy: true, host: "localhost", token: "test", home: filepath.Join(base, "vm"), logDir: filepath.Join(base, "data", "logs"), logfile: filepath.Join(base, "log")}
	os.MkdirAll(s.logDir, 0700)
	setPID := func(pid string) { os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":`+pid+`}`), 0600) }
	setPID("120")
	defer func() { s.mu.Lock(); s.unmount(); s.mu.Unlock() }()
	post := func(act string) {
		send(s, "POST", s.host, "/test", "http://localhost", url.Values{"act": {act}, "enabled": {"yes"}, "write": {"yes"}})
	}
	post("folder-public")
	if s.mount == nil || s.mount.Writable || s.bridge == nil {
		t.Fatal("quick share", s.folderNote)
	}
	dir := s.mount.Folder
	if dir != filepath.Join(user, "GBOS Shared") {
		t.Fatal(dir)
	}
	os.WriteFile(filepath.Join(dir, "中文 #1.txt"), []byte("hello"), 0600)
	page := send(s, "GET", s.host, "/test?tab=folders", "", nil).Body.String()
	if !strings.Contains(page, s.bridge.code()) || !strings.Contains(page, "首次连接") {
		t.Fatal("missing pairing UI")
	}
	if out := os.Getenv("GBOS_LAYOUT_DIR"); out != "" {
		os.WriteFile(filepath.Join(out, "folders.html"), []byte(page), 0600)
		s.cfg.DirectFiles = true
		os.WriteFile(filepath.Join(out, "tools.html"), send(s, "GET", s.host, "/test?tab=folders", "", nil).Body.Bytes(), 0600)
		s.cfg.DirectFiles = false
	}
	var token, pin string
	check := func(method, op, id string, want int) string {
		r := httptest.NewRequest(method, "http://"+filesAddress+"/"+op+"?id="+url.QueryEscape(id), strings.NewReader("bytes"))
		r.Header.Set("X-GBOS-Code", pin)
		r.Header.Set("Authorization", token)
		w := httptest.NewRecorder()
		s.filesRequest(s.bridge, w, r)
		if w.Code != want {
			t.Fatalf("%s %s %s: %d wanted %d", method, op, id, w.Code, want)
		}
		return w.Body.String()
	}
	if len(check("GET", "", "", 200)) != len(guestAPK) {
		t.Fatal("apk")
	}
	check("GET", "list", "pc", 401)
	pin = s.bridge.code()
	s.bridge.until = time.Now().Add(-time.Minute)
	check("POST", "pair", "", 403)
	post("folder-pair")
	pin = "bad"
	for i := 0; i < 5; i++ {
		check("POST", "pair", "", 403)
	}
	if s.bridge.code() != "" {
		t.Fatal("retry cap")
	}
	post("folder-pair")
	pin = s.bridge.code()
	key := check("POST", "pair", "", 200)
	check("POST", "pair", "", 403)
	auth := func() {
		h := hmac.New(sha256.New, []byte(key))
		h.Write([]byte(check("GET", "session", "", 200)))
		token = "Bearer " + base64.StdEncoding.EncodeToString(h.Sum(nil))
	}
	auth()
	id := s.mount.docID()
	if !strings.Contains(check("GET", "list", "pc", 200), id) || !strings.Contains(check("GET", "list", id, 200), "中文 #1.txt") {
		t.Fatal("listing")
	}
	if check("GET", "file", id+"/中文 #1.txt", 200) != "hello" {
		t.Fatal("read")
	}
	check("GET", "file", id+"/../secret", 403)
	check("PUT", "create", id+"/new.txt", 403)
	check("PUT", "file", id+"/中文 #1.txt", 403)

	send(s, "POST", s.host, "/test", "http://localhost", url.Values{"act": {"folder-remember-auto"}, "session": {s.mount.snapshot().Session}})
	if !s.cfg.AutoShare || len(s.favorites()) != 1 {
		t.Fatal("remember")
	}
	setPID("121")
	check("GET", "list", "pc", 410)
	send(s, "GET", s.host, "/test?tab=folders", "", nil)
	if s.mount == nil || s.bridge == nil || s.mount.Writable {
		t.Fatal("reconnect")
	}
	check("GET", "list", "pc", 401)
	auth()
	check("GET", "stat", id, 200)
	post("folder-close")
	if s.bridge != nil {
		t.Fatal("bridge active after stop")
	}
	send(s, "POST", s.host, "/test", "http://localhost", url.Values{"act": {"folder-open"}, "folder": {dir}, "write": {"yes"}})
	auth()
	check("PUT", "create", id+"/new.txt", 201)
	check("PUT", "create", id+"/new.txt", 412)
	check("PUT", "file", id+"/new.txt", 204)
	if check("GET", "file", id+"/new.txt", 200) != "bytes" {
		t.Fatal("write")
	}
	post("folder-unpair")
	auth()
	check("GET", "list", "pc", 401)
}

// CI-only disposable share, paired through the actual Android app.
func TestAndroidBridgeFixture(t *testing.T) {
	pinPath := os.Getenv("GBOS_EMULATOR_TEST")
	if pinPath == "" {
		t.Skip()
	}
	base := t.TempDir()
	dir := filepath.Join(base, "Sample")
	os.Mkdir(dir, 0700)
	os.WriteFile(filepath.Join(dir, "guest.txt"), []byte("hello-guest"), 0600)
	s := &server{busy: true, home: filepath.Join(base, "vm"), logDir: filepath.Join(base, "config", "logs"), logfile: filepath.Join(base, "log")}
	os.MkdirAll(s.logDir, 0700)
	os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":123}`), 0600)
	s.mu.Lock()
	if msg := s.mountFolder(dir, false); msg != "" {
		t.Fatal(msg)
	}
	s.beginPair()
	if s.bridge.code() == "" {
		t.Fatal("pair")
	}
	os.WriteFile(pinPath, []byte(s.bridge.code()), 0600)
	s.mu.Unlock()
	time.Sleep(150 * time.Second)
	s.mu.Lock()
	s.unmount()
	s.mu.Unlock()
}
