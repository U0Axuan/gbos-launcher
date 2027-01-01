package main

import (
	"encoding/csv"
	"fmt"
	"io"
	"time"
)

func (r runStats) Mode() string {
	if !r.Detailed {
		return "旧版记录"
	}
	if r.Resumed {
		return "休眠恢复"
	}
	return "正常启动"
}
func (r runStats) Screen() string { return fmt.Sprintf("%dx%d", r.Width, r.Height) }
func (r runStats) Reusable() bool {
	c := settings{CPU: r.CPU, RAM: r.RAM, Screen: r.Screen()}
	return c.valid()
}

func (v view) RunComparison() string {
	if len(v.RecentRuns) < 2 {
		return "再完成一次相同配置的运行后即可比较。"
	}
	a := v.RecentRuns[0]
	for _, b := range v.RecentRuns[1:] {
		if !a.Detailed || !b.Detailed || a.IOThread != b.IOThread || a.Resumed != b.Resumed || a.CPU != b.CPU || a.RAM != b.RAM || a.Width != b.Width || a.Height != b.Height || a.VirGL != b.VirGL || a.TCG != b.TCG || a.SoftwareRenderer != b.SoftwareRenderer {
			continue
		}
		ready := "就绪耗时缺少可比数据"
		if a.ReadySeconds > 0 && b.ReadySeconds > 0 {
			ready = fmt.Sprintf("就绪耗时 %+d 秒", a.ReadySeconds-b.ReadySeconds)
		}
		return fmt.Sprintf("本次减去 %s 的同配置记录 · %s · 平均 CPU %+.1f 个百分点 · 峰值内存 %+d MiB。负载和运行时长会影响结果。", time.Unix(b.EndUnix, 0).Format("01-02 15:04"), ready, a.MeanCPU-b.MeanCPU, a.PeakMiB-b.PeakMiB)
	}
	return "暂无同配置、同启动方式的可比记录。"
}

func writeRunCSV(w io.Writer, runs []runStats) {
	io.WriteString(w, "\uFEFF")
	out := csv.NewWriter(w)
	out.UseCRLF = true
	defer out.Flush()
	out.Write([]string{"结束时间", "启动方式", "核心", "内存GB", "分辨率", "TCG", "VirGL", "检测到软件渲染", "运行秒", "就绪秒", "CPU均值%", "CPU峰值%", "内存峰值MiB", "CPU≥80%秒", "读取峰值MiB/s", "写入峰值MiB/s", "独立I/O线程"})
	for _, r := range runs {
		ready, high, rd, wr := "", "", "", ""
		if r.ReadySeconds > 0 {
			ready = fmt.Sprint(r.ReadySeconds)
		}
		if r.Detailed {
			high, rd, wr = fmt.Sprint(r.HighSeconds), fmt.Sprint(r.PeakRead), fmt.Sprint(r.PeakWrite)
		}
		out.Write([]string{time.Unix(r.EndUnix, 0).Format(time.RFC3339), r.Mode(), fmt.Sprint(r.CPU), fmt.Sprint(r.RAM), r.Screen(), fmt.Sprint(r.TCG), fmt.Sprint(r.VirGL), fmt.Sprint(r.SoftwareRenderer), fmt.Sprint(r.Elapsed), ready, fmt.Sprint(r.MeanCPU), fmt.Sprint(r.PeakCPU), fmt.Sprint(r.PeakMiB), high, rd, wr, fmt.Sprint(r.IOThread)})
	}
}
