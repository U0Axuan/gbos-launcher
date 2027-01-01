package main

import (
	"encoding/json"
	"fmt"
	"strings"
	"time"
)

type runStats struct {
	IOThread                                 bool
	Detailed, Resumed                        bool
	HighSeconds                              int
	PeakRead, PeakWrite                      float64
	Width, Height                            int
	EndUnix                                  int64
	CPU, RAM, Elapsed, ReadySeconds, Samples int
	TCG, VirGL, SoftwareRenderer             bool
	MeanCPU, PeakCPU                         float64
	PeakMiB                                  int64
}

func (s *server) recentRuns() []runStats {
	var runs []runStats
	if json.Unmarshal([]byte(tail(s.sleepReportPath()+".runs.json")), &runs) != nil || len(runs) > 10 {
		return nil
	}
	return runs
}

func (s *server) recordRun(t transfer, c settings) error {
	if !t.VM || s.activeFyde || s.safeRun || t.Samples < 1 {
		return nil
	}
	r := runStats{IOThread: t.IOThread, Detailed: true, Resumed: t.Resumed, HighSeconds: t.HighSeconds, PeakRead: t.PeakRead, PeakWrite: t.PeakWrite, EndUnix: time.Now().Unix(), CPU: c.CPU, RAM: c.RAM, Elapsed: t.Elapsed, ReadySeconds: t.ReadySeconds, Samples: t.Samples, TCG: c.TCG, VirGL: !c.SoftwareGPU, SoftwareRenderer: strings.HasPrefix(t.Renderer, "软件渲染"), MeanCPU: t.MeanCPU, PeakCPU: t.PeakCPU, PeakMiB: t.PeakMiB}
	fmt.Sscanf(c.Screen, "%dx%d", &r.Width, &r.Height)
	runs := append([]runStats{r}, s.recentRuns()...)
	data, err := json.Marshal(runs[:min(10, len(runs))])
	if err != nil {
		return err
	}
	return writeSettings(s.sleepReportPath()+".runs.json", data)
}

func (r runStats) String() string {
	accel, gpu, ready := "WHPX", "VirGL", "未检测到就绪信号"
	if r.TCG {
		accel = "TCG"
	}
	if !r.VirGL {
		gpu = "标准盘"
	}
	if r.IOThread {
		gpu += " · 独立 I/O"
	}
	if r.SoftwareRenderer {
		gpu += "（软件渲染）"
	}
	if r.Width > 0 && r.Height > 0 {
		gpu += fmt.Sprintf(" · %d×%d", r.Width, r.Height)
	}
	if r.ReadySeconds > 0 {
		ready = fmt.Sprintf("就绪 %d 秒", r.ReadySeconds)
	}
	return fmt.Sprintf("%s · %s / %s · %d 核 %d GB · %s · 运行 %d 秒 · 主机 CPU 均值 %.1f%%，峰值 %.1f%% · 常驻内存峰值 %d MiB", time.Unix(r.EndUnix, 0).Format("01-02 15:04"), accel, gpu, r.CPU, r.RAM, ready, r.Elapsed, r.MeanCPU, r.PeakCPU, r.PeakMiB)
}
