package main

import "testing"

func TestWindowBounds(t *testing.T) {
	for _, size := range [][2]int{{1280, 680}, {1280, 648}, {1024, 728}, {800, 560}, {1920, 1040}, {3840, 2080}} {
		for _, dpi := range []int{96, 120, 144, 192} {
			w, h := initialFrame(size[0], size[1], dpi)
			if w >= size[0] || h >= size[1] || w < min(1000, size[0]*9/10) || h < min(800, size[1]*9/10) {
				t.Fatalf("%v @%d: %dx%d", size, dpi, w, h)
			}
		}
	}
	if w, h := initialFrame(1280, 680, 96); w != 1190 || h != 656 {
		t.Fatal(w, h)
	}
}
