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

func TestResourcePlan(t *testing.T) {
	for _, c := range []struct {
		threads              int
		total, avail, commit uint64
		want                 resourcePlan
	}{
		{8, 16, 12, 16, resourcePlan{4, 6}}, {4, 8, 4, 10, resourcePlan{2, 3}},
		{8, 16, 12, 3, resourcePlan{4, 2}}, {2, 4, 3, 3, resourcePlan{1, 2}},
		{8, 16, 2, 10, resourcePlan{}}, {8, 0, 0, 0, resourcePlan{}}, {1, 8, 4, 4, resourcePlan{}},
	} {
		if got := planForHost(c.threads, c.total*gib, c.avail*gib, c.commit*gib); got != c.want {
			t.Fatal(c, got)
		}
	}
}
func TestSpeedHint(t *testing.T) {
	v := transfer{History: []float64{80, 90, 80, 90, 85, 80, 95, 90, 80, 100}}
	if v.SpeedHint() == "" {
		t.Fatal("missing sustained load hint")
	}
	v.History[8] = 10
	if v.SpeedHint() != "" {
		t.Fatal("transient spike")
	}
	v.Renderer = "软件渲染 · SwiftShader"
	if v.SpeedHint() == "" {
		t.Fatal("missing renderer hint")
	}
}

func TestVirGLRenderCap(t *testing.T) {
	c := defaultSettings()
	c.VirGL720 = true
	c.Screen = "3840x2160"
	if c.resolved() != "1280x720" || c.Screen != "3840x2160" {
		t.Fatal(c)
	}
	c.SoftwareGPU = true
	if c.resolved() != c.Screen {
		t.Fatal("standard disk changed")
	}
	c.SoftwareGPU = false
	c.Screen = "960x540"
	if c.resolved() != c.Screen {
		t.Fatal("upscaled")
	}
}
