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

func TestRestoreWindow(t *testing.T) {
	for _, tc := range []struct{ was, want savedWindow }{
		{savedWindow{140, 90, 840, 510, 96, true}, savedWindow{140, 90, 840, 510, 96, true}},
		{savedWindow{1200, 610, 1040, 720, 96, false}, savedWindow{240, 0, 1040, 680, 96, false}},
		{savedWindow{100, 100, 900, 600, 144, false}, savedWindow{100, 100, 600, 400, 96, false}},
		{savedWindow{1800, 40, 1040, 720, 96, true}, savedWindow{45, 12, 1190, 656, 96, false}},
		{savedWindow{1, 1, 999999, 1, 0, true}, savedWindow{45, 12, 1190, 656, 96, false}},
	} {
		if got := tc.was.fit(0, 0, 1280, 680, 96); got != tc.want {
			t.Errorf("%v gave %v want %v", tc.was, got, tc.want)
		}
	}
	left := savedWindow{-1700, 80, 1200, 800, 120, true}
	if left.fit(-1920, 40, 1920, 1040, 120) != left {
		t.Fatal("secondary display")
	}
}
func TestNativeCloseState(t *testing.T) {
	s := server{host: "localhost", token: "test"}
	for _, tc := range []struct {
		busy bool
		path string
		code int
	}{{false, "test", 204}, {true, "test", 409}, {true, "wrong", 404}} {
		s.busy = tc.busy
		res := send(&s, "GET", s.host, "/"+tc.path+"?ui=window-state", "", nil)
		if res.Code != tc.code {
			t.Fatal(tc, res.Code)
		}
	}
}

func TestStatusLabels(t *testing.T) {
	v := view{Installed: true, Unclean: true}
	if v.stateLabel() != "磁盘待检查" {
		t.Fatal(v.stateLabel())
	}
	v.Busy = true
	v.Task.Active = true
	v.Task.Paused = true
	if v.stateLabel() != "已暂停下载" {
		t.Fatal(v.stateLabel())
	}
}
