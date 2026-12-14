package main

// Win32 uses physical pixels for a per-monitor aware top-level window.
// Constrain the outer frame, including the caption and resize borders.
func initialFrame(width, height, dpi int) (int, int) {
	if dpi < 96 {
		dpi = 96
	}
	fit := func(work, ideal int) int {
		margin := min(work/40, 12*dpi/96)
		return max(1, min(ideal*dpi/96, work-2*margin))
	}
	return fit(width, 1190), fit(height, 840)
}
