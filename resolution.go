package main

import (
	"fmt"
	"runtime"
)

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
	size := c.Screen
	if size == "auto" {
		size = hostResolution(c.Full)
	}
	if c.VirGL720 && !c.SoftwareGPU {
		var width, height int
		if n, _ := fmt.Sscanf(size, "%dx%d", &width, &height); n == 2 && (width > 1280 || height > 720) {
			return "1280x720"
		}
	}
	return size
}

type resourcePlan struct{ CPU, RAM int }

func planForHost(threads int, total, available, commit uint64) resourcePlan {
	// Reserve half the host and leave headroom for other Windows processes.
	budget := min(total/2, available, commit)
	if threads < 2 || budget < 2*gib || available < 3*gib || commit < 3*gib {
		return resourcePlan{}
	}
	return resourcePlan{min(4, threads/2), int(min(6, budget/gib, (available-gib)/gib, (commit-gib)/gib))}
}

func (v view) SpeedPlan() resourcePlan {
	total, available, commit := hostMemory()
	return planForHost(runtime.NumCPU(), total, available, commit)
}
