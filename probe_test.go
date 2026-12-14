package main

import (
	"context"
	"net/url"
	"strings"
	"testing"
	"time"
)

func TestStartupProbe(t *testing.T) {
	s := server{host: "localhost", token: "test", logDir: t.TempDir(), home: t.TempDir()}
	release := make(chan struct{})
	s.mu.Lock()
	s.probeHost(func(context.Context) string { <-release; return "WHPX 未启用" })
	s.probeHost(func(context.Context) string { t.Error("duplicate probe"); return "" })
	s.mu.Unlock()
	r := send(&s, "GET", s.host, "/test", "", nil)
	if r.Code != 200 || !strings.Contains(r.Body.String(), "正在检查虚拟化") {
		t.Fatal("no loading state")
	}
	send(&s, "POST", s.host, "/test", "", url.Values{"act": {"launch"}, "trust": {"yes"}})
	if s.busy || s.logfile != "" {
		t.Fatal("launched before host check")
	}
	close(release)
	until := time.Now().Add(2 * time.Second)
	for {
		s.mu.Lock()
		done := !s.probing && s.hostInfo == "WHPX 未启用"
		s.mu.Unlock()
		if done {
			break
		}
		if time.Now().After(until) {
			t.Fatal("probe timeout")
		}
		time.Sleep(time.Millisecond)
	}
}
