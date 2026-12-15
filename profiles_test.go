package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestIsolatedInstances(t *testing.T) {
	base := t.TempDir()
	s := &server{home: filepath.Join(base, "VM"), logDir: filepath.Join(base, "app", "Logs"), host: "localhost", token: "test"}
	os.MkdirAll(s.logDir, 0700)
	s.restoreLocation()
	s.loadConfig()
	s.loadMachines()
	original := s.home
	s.cfg.StandardXSAVE = true
	if s.saveConfig(s.cfg) != nil {
		t.Fatal()
	}
	send(s, "POST", s.host, "/test", "", url.Values{"act": {"machine-new"}, "name": {"开发"}})
	if s.cfg.StandardXSAVE || s.home == original || !s.conflicts(original) || s.machine().Name != "开发" {
		t.Fatal(s.home, s.status)
	}
	other := s.home
	s.cfg.RAM = 10
	if s.saveConfig(s.cfg) != nil {
		t.Fatal()
	}
	send(s, "POST", s.host, "/test", "", url.Values{"act": {"machine-switch"}, "id": {""}})
	if !s.cfg.StandardXSAVE || s.home != original || !s.conflicts(other) || s.cfg.RAM == 10 {
		t.Fatal(s.home, s.cfg)
	}
	send(s, "POST", s.host, "/test", "", url.Values{"act": {"machine-switch"}, "id": {"../../"}})
	if s.home != original {
		t.Fatal()
	}
}
func TestGuestToolsText(t *testing.T) {
	d := t.TempDir()
	s := &server{logfile: filepath.Join(d, "run"), host: "127.0.0.1:12345", token: "test", busy: true}
	b, _ := json.Marshal(transfer{VM: true, PID: 282})
	os.WriteFile(s.logfile+".json", b, 0600)
	if s.startLink() != nil {
		t.Fatal()
	}
	x := s.link
	x.sent[0].Text = "中文输入"
	for _, verb := range []string{"GET", "POST"} {
		req := httptest.NewRequest(verb, "http://"+s.guestHost()+"/"+x.key+"?exchange=text", strings.NewReader("回传"))
		req.Header.Set("Origin", "http://"+s.guestHost())
		w := httptest.NewRecorder()
		s.serve(w, req)
		if w.Code != http.StatusOK || verb == "GET" && w.Body.String() != "中文输入" {
			t.Fatal(w.Code, w.Body)
		}
	}
	if x.sent[1].Text != "回传" {
		t.Fatal()
	}
}
func TestHardwareInputsInCorrectForm(t *testing.T) {
	s := server{host: "localhost", token: "test", logDir: filepath.Join(t.TempDir(), "Logs")}
	s.loadConfig()
	w := send(&s, "GET", s.host, "/test?tab=downloads", "", nil)
	html := w.Body.String()
	for _, scope := range []string{"hardware", "downloads"} {
		_, rest, ok := strings.Cut(html, "name=\"scope\" value=\""+scope+"\"")
		form, _, _ := strings.Cut(rest, "</form>")
		for _, key := range []string{"battery", "renderer", "offline", "autoshare", "nic", "tablet", "iso", "discard"} {
			if !ok || strings.Contains(form, "name=\""+key+"\"") != (scope == "hardware") {
				t.Fatalf("bad field %s in %s", key, scope)
			}
		}
	}
}
func TestLastGoodIsBoundToDisk(t *testing.T) {
	home := t.TempDir()
	s := server{home: home, logDir: filepath.Join(home, "Logs")}
	s.loadConfig()
	s.cfg.StandardXSAVE = true
	s.cfg.Battery = true
	s.rememberGood(transfer{PID: 7, Desktop: true})
	s.cfg.RAM = 12
	s.cfg.SoftwareGPU = true
	s.restoreGood()
	if s.cfg.RAM != 12 {
		t.Fatal("mixed user disks")
	}
	s.cfg.SoftwareGPU = false
	s.restoreGood()
	if s.cfg.RAM != 6 || s.cfg.Battery || !s.cfg.StandardXSAVE {
		t.Fatal(s.cfg)
	}
}
