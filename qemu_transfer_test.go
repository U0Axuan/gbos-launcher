package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestQEMUSample(t *testing.T) {
	h := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Range") != "bytes=0-524287" {
			t.Error("missing range")
		}
		w.Header().Set("Content-Range", "bytes 0-524287/206615928")
		w.WriteHeader(206)
		w.Write([]byte("MZ"))
		w.Write(make([]byte, 524286))
	}))
	defer h.Close()
	q := measure(3, qemuRoute, h.URL, h.Client())
	if q.Rate <= 0 || measure(0, "GitHub", h.URL, h.Client()).Rate != 0 {
		t.Fatal(q)
	}
	if prefer([]sample{{}, {}, {Rate: q.Rate + 1}, q}).DirectRecovery {
		t.Fatal("QEMU changed recovery route")
	}
	if !strings.Contains(manager, qemuSetupURL) {
		t.Fatal("QEMU URL out of sync")
	}
}

func TestFileProgress(t *testing.T) {
	v := transfer{Phase: "qemu", Source: "QEMU 12.0.0-rc4 · 官方四路", Active: true, Total: 206615928, Done: 9 << 20, Speed: 0.1}
	if !v.QEMUDownload() || v.Percent() != 4 || v.Rate() != "102 KiB/s" || !strings.Contains(v.ETA(), "31 分钟") {
		t.Fatal(v.Rate(), v.ETA())
	}
	v.Paused = true
	if v.ETA() != "" || v.Rate() != "已暂停" {
		t.Fatal("paused")
	}
	v.Paused = false
	v.Total = 0
	if v.ETA() != "" {
		t.Fatal("unknown total")
	}
}
