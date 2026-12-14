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

type savedWindow struct {
	X, Y, W, H, DPI int
	Maximized       bool
}

func (s savedWindow) valid() bool {
	return s.W > 0 && s.H > 0 && s.W <= 65536 && s.H <= 65536 && s.X >= -1000000 && s.X <= 1000000 && s.Y >= -1000000 && s.Y <= 1000000 && s.DPI >= 96 && s.DPI <= 768
}

// Keep the title bar and controls reachable after a resolution or DPI change.
func (s savedWindow) fit(left, top, width, height, dpi int) savedWindow {
	if dpi < 96 || dpi > 768 {
		dpi = 96
	}
	if !s.valid() || s.X+s.W <= left || s.X >= left+width || s.Y+s.H <= top || s.Y >= top+height {
		w, h := initialFrame(width, height, dpi)
		return savedWindow{left + (width-w)/2, top + (height-h)/2, w, h, dpi, false}
	}
	s.W = min(width, max(520*dpi/96, (s.W*dpi+s.DPI/2)/s.DPI))
	s.H = min(height, max(360*dpi/96, (s.H*dpi+s.DPI/2)/s.DPI))
	s.X = max(left, min(s.X, left+width-s.W))
	s.Y = max(top, min(s.Y, top+height-s.H))
	s.DPI = dpi
	return s
}
