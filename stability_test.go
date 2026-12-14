package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func passProbe(string) error { return nil }
func TestInstanceLifetime(t *testing.T) {
	dir := t.TempDir()
	lock, e := acquireInstance(dir)
	if e != nil {
		t.Fatal(e)
	}
	if second, e := acquireInstance(dir); e == nil {
		second.Close()
		t.Fatal("second instance allowed")
	}
	lock.Close()
	after, e := acquireInstance(dir)
	if e != nil {
		t.Fatal(e)
	}
	after.Close()
}
func TestProbeFailures(t *testing.T) {
	for _, failAt := range []int{1, 2} {
		dir := t.TempDir()
		path := filepath.Join(dir, "GBOS-Launcher.exe")
		os.WriteFile(path, []byte("original"), 0600)
		count := 0
		e := replaceLauncher(path, []byte("new"), func(file string) error {
			count++
			b, e := os.ReadFile(file)
			if e != nil || string(b) != "new" {
				t.Fatal("wrong program")
			}
			if count == failAt {
				return fmt.Errorf("injected failure")
			}
			return nil
		})
		old, _ := os.ReadFile(path)
		entries, _ := os.ReadDir(dir)
		if e == nil || count != failAt || string(old) != "original" || len(entries) != 1 {
			t.Fatal(failAt, e, string(old))
		}
	}
}
func TestEmbeddedHealth(t *testing.T) {
	if e := selfTest(); e != nil {
		t.Fatal(e)
	}
	if p := os.Getenv("GBOS_TEST_NATIVE"); p != "" {
		if e := probeLauncher(p, currentVersion); e != nil {
			t.Fatal(e)
		}
		if e := probeLauncher(p, "v99.0.0"); e == nil || !strings.Contains(e.Error(), "版本") {
			t.Fatal(e)
		}
	}
}

func TestConfigRecovery(t *testing.T) {
	s := server{logDir: filepath.Join(t.TempDir(), "Logs")}
	s.loadConfig()
	cfg := s.cfg
	cfg.CPU = 9
	if e := s.saveConfig(cfg); e != nil {
		t.Fatal(e)
	}
	path := s.configPath()
	os.WriteFile(path, []byte("{"), 0600)
	s.loadConfig()
	data, _ := os.ReadFile(path)
	if s.cfg != cfg || s.configNotice == "" || string(data) != "{" {
		t.Fatal("failed backup recovery")
	}
	os.WriteFile(path+".bak", []byte("{}"), 0600)
	s.loadConfig()
	if s.cfg.CPU != 4 || s.configNotice == "" {
		t.Fatal("invalid backup accepted")
	}
	if e := s.saveConfig(cfg); e != nil {
		t.Fatal(e)
	}
	s.loadConfig()
	if s.cfg != cfg || s.configNotice != "" {
		t.Fatal("failed repair")
	}
}
