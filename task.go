package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type transfer struct {
	IOThread                                    bool
	Resumed                                     bool
	HighSeconds                                 int
	PeakRead, PeakWrite                         float64
	Samples                                     int
	MeanCPU, PeakCPU                            float64
	PeakMiB                                     int64
	PowerNote, ADBStatus, ADBAddress, USBStatus string
	CanShutdown, CanRepair, ADBBusy, ADBDirect  bool
	CanSleep, Preview, Frozen, Desktop          bool
	SleepProbe, Renderer, DataUsage             string
	Phase, RouteNote, Failure                   string
	Sampled                                     bool
	CPUPercent, Reads, Writes                   float64
	Resident                                    int64
	History                                     []float64
	VM, CanPower, Migration                     bool
	PID, Elapsed, ReadySeconds                  int
	Boot                                        string
	Stage, Source                               string
	Done, Total                                 int64
	Speed                                       float64
	Active, Paused                              bool
}

func (t transfer) Uptime() string {
	return fmt.Sprintf("%02d:%02d:%02d", t.Elapsed/3600, t.Elapsed/60%60, t.Elapsed%60)
}
func (s *server) power(act, pid string) {
	t := s.progress()
	if !t.VM || t.PID <= 0 || fmt.Sprint(t.PID) != pid {
		return
	}
	switch act {
	case "shutdown", "restart":
		if !(t.CanPower || t.CanShutdown) || s.activeFyde && act == "restart" {
			return
		}
	case "adb-repair":
		if !t.CanRepair || t.ADBBusy || t.Frozen || s.safeRun || s.activeFyde || s.cfg.Offline {
			s.record("当前无法修复 ADB，请检查网络、暂停状态和会话")
			return
		}
		if _, err := os.Stat(s.logfile + ".inbox"); !os.IsNotExist(err) {
			s.record("文件传输正在进行，请完成后再修复 ADB")
			return
		}
	case "hibernate":
		if !t.Frozen || !t.CanSleep || s.activeFyde || s.safeRun {
			return
		}
	case "freeze":
		if !t.CanPower {
			return
		}
	case "thaw":
		if !t.Frozen {
			return
		}
	case "preview", "hide-preview":
	default:
		return
	}
	path := s.logfile + ".power"
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		s.status = "正在处理上一条虚拟机指令，请稍后再试。"
		s.record(s.status)
		return
	}
	if os.WriteFile(path+".tmp", []byte(act), 0600) != nil || os.Rename(path+".tmp", path) != nil {
		s.status = "未能发送控制请求，请检查日志目录写入权限。"
		s.record(s.status)
	} else if msg := map[string]string{"shutdown": "关机请求已提交，等待虚拟机响应", "restart": "重启请求已提交，等待正常关机", "adb-repair": "已提交本次 ADB 连接修复"}[act]; msg != "" {
		s.record(msg)
	}
}
func (t transfer) Rate() string {
	if t.Paused {
		return "已暂停"
	}
	if t.Speed <= 0 {
		return "测速中…"
	}
	if t.Speed < 1 {
		return fmt.Sprintf("%.0f KiB/s", t.Speed*1024)
	}
	return fmt.Sprintf("%.1f MiB/s", t.Speed)
}

func (t transfer) ETA() string {
	if !t.Active || t.Paused || t.Speed <= 0 || t.Total <= t.Done || t.Done <= 0 {
		return ""
	}
	sec := int(float64(t.Total-t.Done) / 1048576 / t.Speed)
	if sec < 60 {
		return "当前文件预计不到 1 分钟"
	}
	if sec >= 3600 {
		return fmt.Sprintf("当前文件预计还需 %d 小时 %d 分钟", sec/3600, sec/60%60)
	}
	return fmt.Sprintf("当前文件预计还需 %d 分钟", (sec+30)/60)
}

func (t transfer) Percent() int {
	if t.Total <= 0 {
		return 0
	}
	return min(100, int(t.Done*100/t.Total))
}
func (t transfer) Volume() string {
	total := "未知"
	if t.Total > 0 {
		total = fmt.Sprintf("%.1f MiB", float64(t.Total)/1048576)
	}
	return fmt.Sprintf("%.1f MiB / %s", float64(t.Done)/1048576, total)
}
func (s *server) progress() transfer {
	var t transfer
	if !s.busy || s.logfile == "" {
		return t
	}
	b, _ := os.ReadFile(s.logfile + ".json")
	_ = json.Unmarshal(b, &t)
	return t
}
func (s *server) control(act string) {
	if !s.progress().Active {
		return
	}
	path := s.logfile + ".control"
	if err := os.WriteFile(path, []byte(act), 0600); err != nil {
		s.status = err.Error()
		return
	}
	s.status = map[string]string{"pause": "已请求暂停，等待当前分段结束。", "resume": "继续下载。", "cancel": "正在取消，保留已下载的数据。"}[act]
}
func (s *server) decorate(v *view, tab string) {
	switch tab {
	case "settings", "tasks", "tools", "storage", "maintenance", "vault", "share", "folders", "downloads":
		v.Tab = tab
	}
	v.Checking = s.checking
	v.Next = s.next.Tag
	v.UpdateNote = s.updateNote
	v.Updated = s.updated
	v.Testing = s.testing
	v.Routes = s.routes
	v.Samples = s.samples
	s.storage(v)
	v.VirGL = filesExist(s.home, "prepared/base-virgl.qcow2")
	v.UserDisk = filesExist(s.home, "prepared/userdata.qcow2")
	if !s.cfg.SoftwareGPU {
		v.UserDisk = filesExist(s.home, "prepared/userdata-virgl.qcow2")
	}
	if v.Tab == "vault" {
		v.Points, v.PointSummary = points(s.home, false, !s.cfg.SoftwareGPU, v.Machine.Image != "")
		v.Trashed, v.BinSummary = points(s.home, true, !s.cfg.SoftwareGPU, v.Machine.Image != "")
	}
	if !v.Installed && !v.Busy && v.Tab == "" {
		v.SharedRecovery = s.recoverySource() != ""
	}
	v.FydeDisk = filesExist(s.home, "fyde-system.qcow2")
	v.FydeDirty = filesExist(s.home, ".fyde-unclean")
	v.Task = s.progress()
	if v.Task.VM {
		if action, e := os.ReadFile(s.logfile + ".power"); e == nil {
			switch string(action) {
			case "shutdown", "restart":
				v.Task.PowerNote = "指令已提交，等待控制进程接收…"
				v.Task.CanPower = false
				v.Task.CanShutdown = false
			case "adb-repair":
				v.Task.ADBStatus = "等待控制进程接收修复请求…"
				v.Task.CanRepair = false
			}
		}
	}
	if s.safeRun {
		v.Task.CanSleep = false
	}
	s.rememberGood(v.Task)
	v.Events = append([]event(nil), s.events...)
	v.Sharing = s.link != nil && time.Now().Before(s.link.expires) && s.link.pid == v.Task.PID && v.Task.VM
	v.Blocked = !s.cfg.TCG && hostBlock(s.hostInfo) != ""
	if s.mount != nil && v.Task.PID > 0 && v.Task.PID != s.mount.pid {
		s.unmount()
		s.folderNote = "虚拟机进程已更换，原共享已停止。"
	}
	if s.sharedPID != v.Task.PID && v.Task.VM && v.Task.PID > 0 && !s.activeFyde && !s.safeRun && s.cfg.AutoShare && !s.cfg.Offline {
		s.sharedPID = v.Task.PID
		for _, item := range s.favorites() {
			if note := s.mountFolder(item.Path, false); note != "" {
				s.folderNote = note
			}
		}
	}
	for _, item := range s.additional {
		v.MoreShares = append(v.MoreShares, item.snapshot())
	}
	if s.mount != nil {
		v.Mount = s.mount.snapshot()
	}
	if v.Tab == "folders" {
		v.Favorites = s.favorites()
		v.Bridge = s.bridge != nil
		v.PairCode = s.bridge.code()
		v.Paired = v.Bridge && s.bridge.key != ""
		if !v.Bridge {
			if st, err := os.Stat(s.pairFile()); err == nil && st.Size() == 48 {
				v.Paired = true
			}
		}
		if v.Mount != nil {
			v.Saved = s.favorite(v.Mount.Folder).Path != ""
		}
	}
	v.FolderDraft, v.FolderNote = s.folderDraft, s.folderNote
	if v.Tab == "share" {
		v.Exchange = s.exchangeData(false)
	} else if v.Sharing {
		v.Exchange.Sync = s.link.clip != nil
	}
	v.Sleeping = filesExist(s.home, "prepared/userdata.sleep") || filesExist(s.home, "prepared/userdata-virgl.sleep")
	v.Unclean = filesExist(s.home, "prepared/.unclean")
	if !s.cfg.SoftwareGPU {
		v.Unclean = filesExist(s.home, "prepared/.unclean-virgl")
	}
	if v.Machine.Image != "" {
		v.Unclean = v.FydeDirty
		v.UserDisk = v.FydeDisk
		if v.Tab == "vault" {
			v.Installed = v.FydeDisk
		}
	}
	v.Hypervisor = "WHPX 未确认，点击检查"
	if strings.Contains(s.hostInfo, "WHPX 已启用") {
		v.Hypervisor = "WHPX 功能已启用"
	}
	if strings.Contains(s.hostInfo, "WHPX 未启用") {
		v.Hypervisor = "WHPX 未启用，请先开启"
	}
	if strings.Contains(s.hostInfo, "监控程序未运行") {
		v.Hypervisor = "Windows 监控程序未运行"
	}
	if v.Task.Stage != "" {
		v.Status = v.Task.Stage
	}
	v.Info = s.runtimeInfo()
	if !v.Installed {
		v.Cache = cacheSize(s.home, "ruby-recovery.part")
		v.Archived = cacheSize(s.home, "ruby-recovery.zip")
	}
	v.Help = fixFor(s.installFault)
	if v.Testing {
		v.Status = "正在检测下载线路。"
	}
	v.State = v.stateLabel()
}

type event struct{ Time, Text string }

func (s *server) record(label string) {
	s.events = append([]event{{time.Now().Format("15:04:05"), label}}, s.events...)
	if len(s.events) > 12 {
		s.events = s.events[:12]
	}
}
func actionName(action string) string {
	names := map[string]string{"compact": "压缩磁盘", "grow": "扩容 Android 数据分区", "expand": "扩容磁盘", "repair": "修复 QEMU", "rollback": "回滚脚本", "fyde": "启动 FydeOS", "install": "安装虚拟机", "launch": "安装或启动", "gpucheck": "加速环境实测", "virgl": "VirGL 图形启动", "update": "更新组件", "clone-vulkan": "创建 Vulkan 无蓝牙副本", "clone-bt": "创建蓝牙修复副本", "clone-pastel": "创建 Vulkan 测试副本", "migrate": "迁移磁盘", "snapshot": "创建快照", "verify": "校验快照", "restore": "恢复快照", "backup": "独立备份", "import-backup": "恢复备份", "recycle": "快照移入回收站", "undelete": "移回快照", "purge": "删除快照"}
	if n := names[action]; n != "" {
		return n
	}
	return "虚拟机任务"
}
func (v view) stateLabel() string {
	switch {
	case v.Task.VM:
		if v.Task.Stage != "" {
			return v.Task.Stage
		}
		return "虚拟机进程运行中"
	case v.Task.Paused:
		return "已暂停下载"
	case v.Task.Active:
		return "正在下载"
	case v.Task.Migration:
		return "正在迁移"
	case v.Busy:
		return "任务进行中"
	case v.Blocked:
		return "WHPX 未就绪"
	case v.Machine.Image != "":
		if v.FydeDisk {
			return "已有系统盘"
		}
		return "待安装"
	case v.Sleeping:
		return "已休眠"
	case v.Unclean:
		return "磁盘待检查"
	case v.Installed:
		return "已关机"
	case v.Archived != "":
		return "本地镜像待校验"
	case v.Cache != "":
		return "安装未完成 · 可继续"
	case v.Version != "":
		return "待准备磁盘"
	default:
		return "首次安装"
	}
}

func (t transfer) QEMUDownload() bool {
	return t.Phase == "qemu" && strings.HasPrefix(t.Source, "QEMU ")
}

func (s *server) runtimeInfo() string {
	if strings.Contains(s.hostInfo, "未找到 Python") {
		if filesExist(filepath.Dir(portable(s.home)), "python.exe") {
			return strings.Split(s.hostInfo, "未找到 Python")[0] + "便携 Python " + pythonVersion
		} else {
			return strings.Split(s.hostInfo, "未找到 Python")[0] + "首次安装将自动获取 Python"
		}
	}
	return s.hostInfo
}

func (t transfer) SpeedHint() string {
	if strings.HasPrefix(t.Renderer, "软件渲染") {
		return "检测到软件渲染。可先降低分辨率，并检查显卡驱动及 VirGL 初始化日志。切换图形模式会切换用户盘。"
	}
	if len(t.History) >= 10 {
		for _, v := range t.History[len(t.History)-10:] {
			if v < 80 {
				return ""
			}
		}
		return "QEMU 连续 10 次采样占用主机 CPU 达 80% 或以上。可先关闭画面预览，检查是否启用了 TCG。"
	}
	return ""
}
