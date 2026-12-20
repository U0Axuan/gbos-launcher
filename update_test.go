package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"debug/pe"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"testing"
)

func TestSelectUpdate(t *testing.T) {
	mk := func(tag string) release {
		name := "GBOS-Launcher-" + tag + "-windows-x64.zip"
		return release{Tag: tag, Assets: []asset{{Name: name, Digest: "sha256:" + strings.Repeat("a", 64), URL: "https://github.com/" + project + "/releases/download/" + tag + "/" + name}}}
	}
	parts := strings.Split(currentVersion, ".")
	patch, err := strconv.Atoi(parts[2])
	if err != nil {
		t.Fatal(err)
	}
	next := parts[0] + "." + parts[1] + "." + strconv.Itoa(patch+1)
	draft := mk("v5.0.0")
	draft.Draft = true
	foreign := mk("v3.0.0")
	foreign.Assets[0].URL = "https://example.org/file.zip"
	v, err := selectRelease([]release{draft, foreign, mk("v0.9.0"), mk(next), mk(currentVersion), mk("v0.1.0")})
	if err != nil || v.Tag != next {
		t.Fatal(v, err)
	}
	invalid := mk("v1.0.0")
	invalid.Assets[0].Digest = ""
	if _, e := selectRelease([]release{invalid}); e == nil {
		t.Fatal("missing digest")
	}
}
func TestUpdateCheck(t *testing.T) {
	if _, e := unpackUpdate([]byte("bad"), ""); e == nil {
		t.Fatal("accepted invalid digest")
	}
	path := os.Getenv("GBOS_TEST_EXE")
	if path == "" {
		return
	}
	exe, err := pe.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer exe.Close()
	resources := exe.Section(".rsrc")
	if resources == nil {
		t.Fatal("missing Windows resources")
	}
	raw, err := resources.Data()
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(raw, []byte("permonitorv2")) || bytes.Count(raw, []byte("\x89PNG\r\n\x1a\n")) < 5 {
		t.Fatal("missing per-monitor DPI manifest or application icons")
	}
	if runtime.GOOS == "windows" {
		if err := probeLauncher(path, currentVersion); err != nil {
			t.Fatal(err)
		}
	}
	data, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	var b bytes.Buffer
	z := zip.NewWriter(&b)
	w, _ := z.Create("GBOS-Launcher.exe")
	w.Write(data)
	z.Close()
	got, e := unpackUpdate(b.Bytes(), fmt.Sprintf("sha256:%x", sha256.Sum256(b.Bytes())))
	if e != nil || !bytes.Equal(data, got) {
		t.Fatal(e)
	}
}
func TestBackup(t *testing.T) {
	path := filepath.Join(t.TempDir(), "GBOS-Launcher.exe")
	os.WriteFile(path, []byte("old"), 0600)
	if e := replaceLauncher(path, []byte("new"), passProbe); e != nil {
		t.Fatal(e)
	}
	old, _ := os.ReadFile(path + "." + currentVersion + ".bak")
	now, _ := os.ReadFile(path)
	if string(old) != "old" || string(now) != "new" {
		t.Fatal("incorrect replacement")
	}
	if replaceLauncher(path, []byte("third"), passProbe) == nil {
		t.Fatal("overwrote backup")
	}
}
func TestRouteSample(t *testing.T) {
	h := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/bad" {
			w.Write([]byte("html"))
			return
		}
		w.Write([]byte("PK\x03\x04"))
		w.Write(make([]byte, 524284))
	}))
	defer h.Close()
	good := measure(0, "fast", h.URL, h.Client())
	bad := measure(1, "bad", h.URL+"/bad", h.Client())
	r := prefer([]sample{good, bad, bad, good})
	if good.Rate <= 0 || bad.Rate != 0 || !r.DirectGit || r.DirectRecovery {
		t.Fatal(r)
	}
}

func TestCompanionUpgrade(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "GBOS-Guest-Tools.apk")
	old := []byte("old companion")
	if err := os.WriteFile(path, old, 0600); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if err := syncCompanion(dir); err != nil {
			t.Fatal(err)
		}
		b, err := os.ReadFile(path)
		if err != nil || !bytes.Equal(b, guestAPK) {
			t.Fatal("APK mismatch")
		}
	}
	files, _ := filepath.Glob(path + ".*.bak")
	if len(files) != 1 {
		t.Fatal(files)
	}
	if b, _ := os.ReadFile(files[0]); !bytes.Equal(b, old) {
		t.Fatal("backup")
	}
}
