package main

import "testing"

func TestGuestResolution(t *testing.T) {
	for _, c := range []struct {
		w, h, dpi int
		full      bool
		want      string
	}{
		{1280, 680, 96, false, "1024x576"}, {1280, 720, 144, true, "1280x720"},
		{1920, 1040, 120, false, "1600x900"}, {3840, 2160, 192, true, "1920x1080"},
		{1280, 650, 150, false, "960x540"}, {0, 0, 0, false, "1280x800"},
	} {
		if got := fitGuest(c.w, c.h, c.dpi, c.full); got != c.want {
			t.Errorf("%+v got %s", c, got)
		}
	}
	c := settings{CPU: 4, RAM: 6, Screen: "auto"}
	if !c.valid() || c.resolved() == "auto" || c.Screen != "auto" {
		t.Fatal(c)
	}
	for _, v := range []string{"1280x720", "1280x800", "1600x900", "1920x1080"} {
		c.Screen = v
		if !c.valid() || c.resolved() != v {
			t.Fatal(v)
		}
	}
}
