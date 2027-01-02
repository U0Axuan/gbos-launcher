package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestResumeDisplayByKey(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "prepared")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	base := filepath.Join(dir, "userdata-virgl")
	c := defaultSettings()
	c.Screen = "1920x1080"
	key := strings.Repeat("a", 64)
	if err := os.WriteFile(base+".sleep", []byte(key), 0600); err != nil {
		t.Fatal(err)
	}
	if restoreDisplay(root, c) != c {
		t.Fatal("legacy session changed")
	}
	for _, tc := range []struct{ key, screen, backend, want, display string }{
		{key, "1152x648", "gtk", "1152x648", "gtk"},
		{key, "1280x720", "invalid", "1280x720", ""},
		{key, "invalid", "gtk", c.Screen, ""},
		{strings.Repeat("b", 64), "1280x720", "sdl", c.Screen, ""},
	} {
		blob, _ := json.Marshal(map[string]string{"Key": tc.key, "Screen": tc.screen, "Backend": tc.backend})
		if err := os.WriteFile(base+".sleep-display.json", blob, 0600); err != nil {
			t.Fatal(err)
		}
		got := restoreDisplay(root, c)
		if got.Screen != tc.want || got.Backend != tc.display {
			t.Fatal(got)
		}
	}
}
