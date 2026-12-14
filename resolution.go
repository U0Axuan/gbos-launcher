package main

import "fmt"

// Use physical pixels. The SDL window needs room for its caption and borders.
func fitGuest(width, height, dpi int, full bool) string {
	if width <= 0 || height <= 0 {
		return "1280x800"
	}
	if !full {
		dpi = min(768, max(96, dpi))
		width -= 24 * dpi / 96
		height -= 56 * dpi / 96
	}
	for _, size := range [][2]int{{1920, 1080}, {1600, 900}, {1440, 810}, {1280, 800}, {1280, 720}, {1152, 648}, {1024, 576}, {960, 540}, {854, 480}, {800, 450}} {
		if width >= size[0] && height >= size[1] {
			return fmt.Sprintf("%dx%d", size[0], size[1])
		}
	}
	return "800x450"
}

func (c settings) resolved() string {
	if c.Screen != "auto" {
		return c.Screen
	}
	return hostResolution(c.Full)
}
