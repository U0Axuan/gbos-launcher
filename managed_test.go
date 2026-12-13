package main

import (
	"net/url"
	"path/filepath"
	"testing"
)

func TestPreferences(t *testing.T) {
	s := &server{host: "localhost", token: "test", logDir: filepath.Join(t.TempDir(), "Logs")}
	f := url.Values{"act": {"save"}, "cpu": {"6"}, "ram": {"8"}, "screen": {"1600x900"}, "china": {"on"}}
	send(s, "POST", s.host, "/test", "", f)
	s.loadConfig()
	if s.cfg.CPU != 6 || s.cfg.RAM != 8 || !s.cfg.China {
		t.Fatal(s.status)
	}
	f.Set("mirror", "http://bad")
	send(s, "POST", s.host, "/test", "", f)
	if s.cfg.Mirror != "" {
		t.Fatal("accepted HTTP")
	}
}

func TestPagesAndOrigin(t *testing.T) {
	s := &server{host: "localhost", token: "test", logDir: filepath.Join(t.TempDir(), "Logs")}
	s.loadConfig()
	for _, tab := range []string{"", "tasks", "settings", "tools", "storage", "maintenance", "vault"} {
		res := send(s, "GET", s.host, "/test?tab="+tab, "", nil)
		if res.Code != 200 || res.Header().Get("Referrer-Policy") != "same-origin" {
			t.Fatal(tab, res.Code)
		}
	}
	if send(s, "POST", s.host, "/test", "null", url.Values{"act": {"install"}}).Code != 403 {
		t.Fatal("accepted null origin")
	}
}
