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

func TestDirectTransfer(t *testing.T) {
	s := &server{host: "127.0.0.1:15000", token: "test", busy: true, logfile: t.TempDir() + "/log"}
	os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":42}`), 0600)
	request := func(pid, mode, origin string) int {
		var body bytes.Buffer
		writer := multipart.NewWriter(&body)
		part, _ := writer.CreateFormFile("file", "test.txt")
		part.Write([]byte("payload"))
		writer.Close()
		req := httptest.NewRequest("POST", "http://"+s.host+"/test?ui=direct&pid="+pid+"&mode="+mode, &body)
		req.Header.Set("Content-Type", writer.FormDataContentType())
		req.Header.Set("Origin", origin)
		w := httptest.NewRecorder()
		s.serve(w, req)
		return w.Code
	}
	origin := "http://" + s.host
	if request("42", "push", origin) != 409 {
		t.Fatal("opt in required")
	}
	s.cfg.DirectFiles = true
	if request("42", "push", "http://other") != 403 || request("43", "push", origin) != 409 || request("42", "install", origin) != 400 {
		t.Fatal("validation")
	}
	go func() {
		for i := 0; i < 100; i++ {
			dir := s.logfile + ".inbox/"
			if b, e := os.ReadFile(dir + "request"); e == nil && string(b) == "42\npush\ntest.txt" {
				os.WriteFile(dir+"result", []byte("已校验 · test.txt"), 0600)
				return
			}
			time.Sleep(20 * time.Millisecond)
		}
		os.RemoveAll(s.logfile + ".inbox")
	}()
	if request("42", "push", origin) != 200 {
		t.Fatal("file not delivered")
	}
	if _, err := os.Stat(s.logfile + ".inbox"); !os.IsNotExist(err) {
		t.Fatal("staging leak")
	}
}

func TestInstallEmbeddedToolsAfterRepair(t *testing.T) {
	s := &server{host: "127.0.0.1:15000", token: "test", busy: true, logfile: t.TempDir() + "/log"}
	os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":42,"ADBDirect":true,"ADBStatus":"已连接"}`), 0600)
	dir := s.logfile + ".inbox/"
	go func() {
		for i := 0; i < 100; i++ {
			if req, e := os.ReadFile(dir + "request"); e == nil {
				data, _ := os.ReadFile(dir + "payload")
				result := "wrong payload"
				if string(req) == "42\ntools\nGBOS-Guest-Tools.apk" && bytes.Equal(data, guestAPK) {
					result = "Guest Tools 已安装并打开"
				}
				os.WriteFile(dir+"result", []byte(result), 0600)
				return
			}
			time.Sleep(20 * time.Millisecond)
		}
		os.RemoveAll(dir)
	}()
	req := httptest.NewRequest("POST", "http://"+s.host+"/test?ui=direct&pid=42&mode=tools", nil)
	req.Header.Set("Origin", "http://"+s.host)
	rec := httptest.NewRecorder()
	s.serve(rec, req)
	if rec.Code != 200 {
		t.Fatal(rec.Code, rec.Body.String())
	}
}
