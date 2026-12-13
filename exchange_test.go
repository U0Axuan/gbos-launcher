package main

import (
	"bytes"
	"mime/multipart"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

func TestExchangeLifetime(t *testing.T) {
	s := server{busy: true, host: "127.0.0.1:17478", token: "hostsecret", logfile: t.TempDir() + "/task"}
	write := func(pid string) {
		if err := os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":`+pid+`,"Sampled":true,"History":[12.5]}`), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write("11")
	if r := send(&s, "GET", s.host, "/hostsecret?tab=tasks", "", nil); !strings.Contains(r.Body.String(), "height:12.5%") {
		t.Fatal("missing chart")
	}
	start := func() string {
		if e := s.startLink(); e != nil {
			t.Fatal(e)
		}
		return "/" + s.link.key
	}
	check := func(method, path, origin string, code int) {
		r := httptest.NewRequest(method, "http://"+s.guestHost()+path, nil)
		r.Header.Set("Origin", origin)
		w := httptest.NewRecorder()
		s.serve(w, r)
		if w.Code != code || strings.Contains(w.Body.String(), s.token) {
			t.Fatalf("%s: %d want %d", path, w.Code, code)
		}
	}
	p := start()
	check("GET", p, "", 200)
	check("POST", p+"?exchange=clear", "http://other", 403)
	check("POST", p+"?exchange=close", "http://"+s.guestHost(), 400)
	s.link.expires = time.Now().Add(-time.Minute)
	check("GET", p, "", 410)
	check("GET", p, "", 404)
	p = start()
	write("12")
	check("GET", p, "", 410)
	check("GET", p, "", 404)
}
func TestExchangeTextLimit(t *testing.T) {
	for _, n := range []int{65536, 65537} {
		var b bytes.Buffer
		m := multipart.NewWriter(&b)
		m.WriteField("text", strings.Repeat("x", n))
		m.Close()
		r := httptest.NewRequest("POST", "/", &b)
		r.Header.Set("Content-Type", m.FormDataContentType())
		_, err := receive(httptest.NewRecorder(), r)
		if (err == nil) != (n == 65536) {
			t.Fatal(n)
		}
	}
}
