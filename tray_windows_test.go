package main

import (
	"runtime"
	"testing"
	"unsafe"
)

func TestTrayABI(t *testing.T) {
	var d iconData
	if runtime.GOARCH == "amd64" && (unsafe.Sizeof(d) != 976 || unsafe.Offsetof(d.Info) != 304 || unsafe.Offsetof(d.Balloon) != 968) {
		t.Fatalf("invalid NOTIFYICONDATAW layout: %d", unsafe.Sizeof(d))
	}
	if err := shellNotify.Find(); err != nil {
		t.Fatal(err)
	}
}
