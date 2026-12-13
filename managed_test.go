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
