package main

import (
	"encoding/binary"
	"net/url"
	"os"
	"path/filepath"
	"testing"
)

func TestInitialDataSize(t *testing.T) {
	root := t.TempDir()
	s := server{home: root, host: "localhost", token: "test", logDir: filepath.Join(root, "Logs")}
	s.loadConfig()
	if s.cfg.InitialGiB() != 16 {
		t.Fatal()
	}
	f := url.Values{"act": {"save"}, "scope": {"hardware"}, "cpu": {"4"}, "ram": {"6"}, "screen": {"auto"}, "datasize": {"64"}}
	save := func() { send(&s, "POST", s.host, "/test", "", f); s.loadConfig() }
	save()
	if s.cfg.InitialGiB() != 64 {
		t.Fatal(s.status)
	}
	f.Set("datasize", "99")
	save()
	if s.cfg.InitialGiB() != 64 {
		t.Fatal("invalid capacity accepted")
	}
	folder := filepath.Join(root, "prepared")
	os.MkdirAll(folder, 0700)
	disk := filepath.Join(folder, "base.qcow2")
	header := make([]byte, 32)
	copy(header, "QFI\xfb")
	binary.BigEndian.PutUint32(header[4:], 3)
	binary.BigEndian.PutUint64(header[24:], 64*gib)
	os.WriteFile(disk, header, 0600)
	f.Set("datasize", "32")
	save()
	if s.cfg.InitialGiB() != 64 {
		t.Fatal("changed installed disk")
	}
	if n, _ := qcowCapacity(disk); n != "64.0 GiB" {
		t.Fatal(n)
	}
	os.WriteFile(disk, []byte("no"), 0600)
	if n, _ := qcowCapacity(disk); n != "" {
		t.Fatal(n)
	}
}

func TestNewDataProfile(t *testing.T) {
	root := t.TempDir()
	s := server{host: "localhost", token: "test", home: filepath.Join(root, "VM"), logDir: filepath.Join(root, "app", "Logs")}
	os.MkdirAll(s.logDir, 0700)
	os.MkdirAll(filepath.Join(s.home, "downloads"), 0700)
	archive := filepath.Join(s.home, "downloads", "ruby-recovery.zip")
	os.WriteFile(archive, []byte("simulate"), 0600)
	s.restoreLocation()
	s.loadConfig()
	s.loadMachines()
	form := url.Values{"act": {"machine-new"}, "name": {"虚拟机2"}, "newsize": {"128"}}
	send(&s, "POST", s.host, "/test", "", form)
	if s.cfg.InitialGiB() != 128 || s.recoverySource() != archive {
		t.Fatal(s.status, s.cfg.DataGiB, s.recoverySource())
	}
	send(&s, "POST", s.host, "/test", "", url.Values{"act": {"machine-switch"}, "id": {""}})
	if s.cfg.InitialGiB() != 16 {
		t.Fatal("default changed")
	}
}
