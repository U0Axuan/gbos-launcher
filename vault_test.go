package main

import (
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestVaultGuards(t *testing.T) {
	home := fixture(t, "prepared/base.qcow2", "prepared/vm.json")
	s := &server{home: home, host: "localhost", token: "test"}
	s.cfg.SoftwareGPU = true
	for _, v := range []url.Values{{"act": {"purge"}, "point": {"20261213-120003-abcdef12"}}, {"act": {"restore"}, "point": {"../../x"}, "confirm": {"yes"}}, {"act": {"import-backup"}, "base": {"relative"}, "confirm": {"yes"}}, {"act": {"restore"}, "point": {"20261213-120003-abcdef12"}}} {
		send(s, "POST", s.host, "/test", "", v)
		if s.busy || s.status == "" {
			t.Fatal("invalid request accepted")
		}
	}
	dir := filepath.Join(home, "snapshots", "20261213-120003-abcdef12")
	os.MkdirAll(dir, 0700)
	os.WriteFile(filepath.Join(dir, "point.json"), []byte(`{"schema":1,"kind":"delta","name":"<script>alert(1)</script>","sha256":"`+strings.Repeat("0", 64)+`"}`), 0600)
	res := send(s, "GET", s.host, "/test?tab=vault", "", nil)
	if res.Code != 200 || strings.Contains(res.Body.String(), "<script>") || !strings.Contains(res.Body.String(), "文件异常") {
		t.Fatal("unsafe or missing snapshot row")
	}
}
