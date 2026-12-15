package main

import (
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

type fakeClip struct {
	seq   uint32
	text  string
	reads int
}

func (c *fakeClip) sequence() uint32               { return c.seq }
func (c *fakeClip) read() (string, uint32, error)  { c.reads++; return c.text, c.seq, nil }
func (c *fakeClip) write(t string) (uint32, error) { c.seq++; c.text = t; return c.seq, nil }
func TestClipSyncLifecycle(t *testing.T) {
	s := &server{busy: true, logfile: t.TempDir() + "/task", host: "127.0.0.1:1234", token: "host"}
	os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":67}`), 0600)
	if s.startLink() != nil {
		t.Fatal()
	}
	target := "http://" + s.guestHost() + "/" + s.link.key + "?exchange=clip"
	run := func(method, body string, want int) string {
		req := httptest.NewRequest(method, target, strings.NewReader(body))
		req.Header.Set("X-GBOS-Clip", "1")
		req.Header.Set("Origin", "http://"+s.guestHost())
		w := httptest.NewRecorder()
		s.serve(w, req)
		if w.Code != want {
			t.Fatalf("expected %d got %d", want, w.Code)
		}
		return w.Body.String()
	}
	c := &fakeClip{seq: 1, text: "old"}
	run("GET", "", 403)
	link := s.link
	link.clip = &clipSession{board: c, last: c.sequence()}
	run("GET", "", 204)
	if c.reads != 0 {
		t.Fatal("read pre-session clipboard")
	}
	c.write("中文🙂")
	if run("GET", "", 200) != "中文🙂" {
		t.Fatal()
	}
	run("GET", "", 204)
	run("POST", "Android", 204)
	run("GET", "", 204)
	for _, bad := range []string{"", "abc\x00extra", strings.Repeat("a", 65537), "\xff"} {
		run("POST", bad, 400)
	}
	if c.text != "Android" || c.reads != 1 {
		t.Fatal("echo or invalid write")
	}
	c.write(strings.Repeat("大", 22000))
	run("GET", "", 204)
	if send(s, "POST", s.host, "/host?exchange=clip-off", "http://"+s.host, nil).Code != 303 {
		t.Fatal()
	}
	run("GET", "", 403)
	link.clip = &clipSession{board: c, last: c.sequence()}
	link.expires = time.Now().Add(-time.Minute)
	run("GET", "", 410)
	if s.link != nil {
		t.Fatal("expired")
	}
}
func TestEmbeddedAPK(t *testing.T) {
	if !verifiedTools() {
		t.Fatal("Guest Tools hash")
	}
	s := &server{busy: true, logfile: t.TempDir() + "/task", host: "127.0.0.1:1234", token: "host"}
	os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":67}`), 0600)
	if s.startLink() != nil {
		t.Fatal()
	}
	if r := send(s, "GET", s.guestHost(), "/"+s.link.key+"?exchange=apk", "", nil); r.Code != 200 || r.Body.Len() != len(guestAPK) {
		t.Fatal(r.Code)
	}
}
