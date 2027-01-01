package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestLogTailWindow(t *testing.T) {
	p := filepath.Join(t.TempDir(), "log")
	for _, s := range []string{"", "短日志", strings.Repeat("a", 48000), "start" + strings.Repeat("b", 47999) + "\xff"} {
		if err := os.WriteFile(p, []byte(s), 0600); err != nil {
			t.Fatal(err)
		}
		if got := tail(p); got != strings.ToValidUTF8(s[max(0, len(s)-48000):], "�") {
			t.Fatal(len(got))
		}
	}
}

func BenchmarkLogTail(b *testing.B) {
	p := filepath.Join(b.TempDir(), "log")
	if err := os.WriteFile(p, []byte(strings.Repeat("x", 96000)), 0600); err != nil {
		b.Fatal(err)
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		if len(tail(p)) != 48000 {
			b.Fatal("short read")
		}
	}
}
