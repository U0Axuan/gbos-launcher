package main

import (
	"crypto/sha256"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

//go:embed manager.py
var manager string

//go:embed vmops.py
var vmops string

//go:embed gpu_builder.py
var gpuBuilder string

//go:embed repair_virgl.py
var repairSource string

func workerScript() string {
	embedded := "GBOS_TOOLS_B64 = \"" + base64.StdEncoding.EncodeToString(guestAPK) + "\"\n"
	src := strings.Replace(manager, "from vmops import monitor, xsave_cmdline, disk_op, launch_vm, migration, UnconfirmedShutdown, AcceleratorError, check_accelerator_error", vmops, 1)
	src = strings.Replace(src, "from gpu_builder import GPU_PACKAGES, gpu_build, GROW_PACKAGES, gpu_ramdisk", gpuBuilder, 1)
	_, body, _ := strings.Cut(repairSource, "# BEGIN CLONE CORE")
	body, _, _ = strings.Cut(body, "# END CLONE CORE")
	src = strings.Replace(src, "    from repair_virgl import repair", "", 1)
	src = strings.Replace(src, "def clone_virgl(", strings.ReplaceAll(body, "manager.PIN", "PIN")+"\ndef clone_virgl(", 1)
	return embedded + strings.Replace(src, "from vault import vault_action", strings.Replace(vaultSource, "from vmops import check_disks, disk_op", "", 1), 1)
}

type devices struct {
	DiskThread, VirGL720                                           bool
	DataGiB                                                        int
	Microphone, HostPointer, Nested                                bool
	CameraID, BluetoothID                                          string
	DirectFiles, ProbeRenderer, AutoShare                          bool
	SoftwareGPU, Offline, Tablet, RNG, LocalTime, Battery, Discard bool
	Backend, NIC, MAC, ExtraISO                                    string
}

type settings struct {
	devices
	CPU, RAM                                            int
	Screen, Mirror                                      string
	China, Full, AutoCheck, TCG, NoAudio, StandardXSAVE bool
}

func (c settings) valid() bool {
	u, e := url.Parse(c.Mirror)
	if (c.Backend != "" && c.Backend != "sdl" && c.Backend != "gtk") ||
		(c.NIC != "" && c.NIC != "e1000e" && c.NIC != "rtl8139") ||
		(c.ExtraISO != "" && (!localPath(c.ExtraISO) || !strings.EqualFold(filepath.Ext(c.ExtraISO), ".iso"))) ||
		(c.MAC != "" && !regexp.MustCompile(`(?i)^[0-9a-f][26ae](:[0-9a-f]{2}){5}$`).MatchString(c.MAC)) || (c.Offline && (c.DirectFiles || c.Battery || c.ProbeRenderer)) {
		return false
	}
	return (c.DataGiB == 0 || allowedDataSize(c.DataGiB)) && c.CPU >= 1 && c.CPU <= 32 && c.RAM >= 2 && c.RAM <= 64 &&
		(c.Screen == "1024x576" || c.Screen == "1440x810" || c.Screen == "2560x1440" || c.Screen == "3840x2160" || c.Screen == "auto" || c.Screen == "960x540" || c.Screen == "1280x720" || c.Screen == "1280x800" || c.Screen == "1600x900" || c.Screen == "1920x1080") &&
		(c.Mirror == "" || (e == nil && u.Scheme == "https" && u.Hostname() != "" && u.User == nil && len(c.Mirror) <= 2048))
}
func (s *server) sleepReportPath() string {
	return s.profileFile(fmt.Sprintf("sleep-test-%x.txt", sha256.Sum256([]byte(s.home))))
}
func (s *server) configPath() string { return s.profileFile("settings.json") }
func (s *server) manage(r *http.Request) {
	f := r.PostForm.Get
	action := f("act")
	if filesExist(s.home, "prepared/userdata.sleep") || filesExist(s.home, "prepared/userdata-virgl.sleep") {
		if action != "launch" && action != "gpucheck" {
			s.status = "请先恢复休眠会话，正常关机后再更改配置或维护。"
			return
		}
	}
	cpu, _ := strconv.Atoi(f("cpu"))
	ram, _ := strconv.Atoi(f("ram"))
	c := settings{s.cfg.devices, cpu, ram, f("screen"), strings.TrimSpace(f("mirror")), f("china") == "on", f("full") == "on", f("autocheck") == "on", f("tcg") == "on", f("noaudio") == "on", f("standardxsave") == "on"}
	if action == "save" {
		switch f("scope") {
		case "hardware":
			capacity := s.cfg.DataGiB
			if f("datasize") != "" && s.machine().Image == "" && !filesExist(s.home, "prepared/base.qcow2") {
				n, err := strconv.Atoi(f("datasize"))
				if err != nil || !allowedDataSize(n) {
					s.status = "请选择支持的分区容量"
					return
				}
				capacity = n
			}
			c.devices = devices{DiskThread: f("diskthread") == "on", VirGL720: f("virgl720") == "on", Nested: f("nested") == "on", HostPointer: f("hostpointer") == "on", Microphone: f("microphone") == "on", CameraID: strings.TrimSpace(f("cameraid")), BluetoothID: strings.TrimSpace(f("bluetoothid")), DataGiB: capacity, DirectFiles: f("directfiles") == "on", ProbeRenderer: f("renderer") == "on", AutoShare: f("autoshare") == "on", SoftwareGPU: f("softwaregpu") == "on", Offline: f("offline") == "on", Tablet: f("tablet") == "on", RNG: f("rng") == "on", LocalTime: f("localtime") == "on", Battery: f("battery") == "on", Discard: f("discard") == "on", Backend: f("backend"), NIC: f("nic"), MAC: strings.TrimSpace(f("mac")), ExtraISO: strings.Trim(strings.TrimSpace(f("iso")), "\"")}
			if c.Microphone && c.NoAudio {
				s.status = "请先开启虚拟声卡"
				return
			}
			for _, id := range []string{c.CameraID, c.BluetoothID} {
				if id != "" && (!regexp.MustCompile("^[a-fA-F0-9]{4}:[a-fA-F0-9]{4}$").MatchString(id) || strings.Contains(id, "0000")) {
					s.status = "USB 设备编号应为 VID:PID 或留空"
					return
				}
			}
			if c.CameraID != "" && strings.EqualFold(c.CameraID, c.BluetoothID) {
				s.status = "摄像头和蓝牙不能重复占用同一 USB 设备"
				return
			}
			if c.Offline && (c.DirectFiles || c.Battery || c.ProbeRenderer) {
				s.status = "离线模式不能使用 ADB 直传、渲染器检测或电量模拟。"
				return
			}
			c.Mirror, c.China, c.AutoCheck = s.cfg.Mirror, s.cfg.China, s.cfg.AutoCheck
		case "downloads":
			c.TCG, c.NoAudio = s.cfg.TCG, s.cfg.NoAudio
			c.StandardXSAVE = s.cfg.StandardXSAVE
			c.CPU, c.RAM, c.Screen, c.Full = s.cfg.CPU, s.cfg.RAM, s.cfg.Screen, s.cfg.Full
		}
	}
	if action != "save" {
		c = s.cfg
	}
	if !c.valid() {
		s.status = "请检查硬件参数和 HTTPS 镜像地址。"
		return
	}
	base := strings.Trim(strings.TrimSpace(f("base")), "\"")
	target := ""
	maintenance := action == "compact" || action == "expand" || action == "grow" || action == "repair" || action == "rollback"
	if maintenance {
		if f("confirm") != "yes" {
			s.status = "请先确认维护操作。"
			return
		}
		if action == "expand" || action == "grow" {
			target = f("size")
			n, err := strconv.Atoi(target)
			if err != nil || n < 1 || n > 2048 || action == "grow" && n > 1024 {
				s.status = "容量无效"
				return
			}
		}
	}
	_, vault := vaultStatus[action]
	if vault {
		if !s.vaultRequest(action, base, f("point"), f("confirm")) {
			return
		}
		target = base
	}
	if m := s.machine(); m.Image != "" && action == "launch" {
		action = "fyde"
		r.PostForm.Set("fydeimage", m.Image)
	}
	safe := action == "safe-launch"
	if safe {
		action = "launch"
		c.CPU = min(c.CPU, 2)
		c.RAM = min(c.RAM, 4)
		c.Screen = "960x540"
		c.NoAudio = true
		c.Full = false
		c.devices = devices{DataGiB: c.DataGiB, SoftwareGPU: c.SoftwareGPU, Offline: true, Discard: c.Discard}
	}
	autoGPU := action == "launch" && !c.SoftwareGPU
	if autoGPU {
		action = "virgl"
	}
	fydeMode := ""
	fydeSize := 64
	if vault && s.machine().Image != "" {
		fydeMode = "vault"
	}
	if action == "fyde" {
		fydeMode = f("fydeMode")
		if fydeMode == "" {
			fydeMode = "live"
		}
		hasDisk := filesExist(s.home, "fyde-system.qcow2")
		switch fydeMode {
		case "live":
		case "install":
			fydeSize, _ = strconv.Atoi(f("fydeSize"))
			if hasDisk || (fydeSize != 32 && fydeSize != 64 && fydeSize != 128 && fydeSize != 256) {
				s.status = "请选择新系统盘容量。已有系统盘请直接启动。"
				return
			}
		case "retry":
			if !hasDisk || f("retryConfirm") != "yes" {
				s.status = "需要先确认重新安装可能清空虚拟盘。"
				return
			}
		case "disk":
			if !hasDisk {
				s.status = "请先安装 FydeOS。"
				return
			}
		default:
			return
		}
		target = strings.Trim(strings.TrimSpace(f("fydeimage")), "\"")
		ext := strings.ToLower(filepath.Ext(target))
		if !officialImage(target) && (!localPath(target) || (ext != ".bin" && ext != ".img")) {
			s.status = "请选择已解压的本机 FydeOS .bin 或 .img 文件。"
			return
		}
	}
	if !autoGPU && action == "virgl" && (!filesExist(s.home, "prepared/base.qcow2", "prepared/vm.json") || f("confirm") != "yes") {
		s.status = "请先完成标准安装并确认独立用户盘。"
		return
	}
	clone := action == "clone-vulkan" || action == "clone-bt" || action == "clone-pastel"
	if clone && (s.machine().Image != "" || c.SoftwareGPU || !filesExist(s.home, "prepared/base-virgl.qcow2", "prepared/userdata-virgl.qcow2") || f("trust") != "yes") {
		s.status = "请使用已有 VirGL 用户盘，确认关闭虚拟机并信任构建工具。"
		return
	}
	if action == "migrate" || clone {
		if f("copy") != "yes" || !filepath.IsAbs(base) || strings.HasPrefix(base, `\\`) || !filesExist(s.home, ".version", "install.ps1", "launcher/launch_googlebook.py", "prepared/vm.json", "prepared/base.qcow2") {
			s.status = "请确认迁移并选择有效的本机父目录。"
			return
		}
		target = filepath.Join(base, "GBOS Launcher", "VM")
		if s.conflicts(target) {
			s.status = "目标目录属于其他实例。"
			return
		}
		if _, e := os.Stat(target); !os.IsNotExist(e) {
			s.status = "目标 VM 目录必须不存在，请更换父目录。"
			return
		}
	}
	if !vault && action != "migrate" && action != "save" && f("trust") != "yes" {
		s.status = "首次使用请确认信任上游组件。"
		return
	}
	if action == "save" {
		if err := s.saveConfig(c); err != nil {
			s.status = "配置保存失败，原设置未变。请检查写入权限和磁盘空间。"
			return
		}
		if c.Mirror != s.cfg.Mirror || c.China != s.cfg.China {
			s.routes = routing{}
			s.samples = nil
		}
		s.cfg = c
		s.status = "已保存，下一次托管启动生效。"
		return
	}
	if err := os.MkdirAll(s.home, 0700); err != nil {
		s.status = err.Error()
		return
	}
	if !maintenance && !vault && !clone && action != "migrate" && action != "update" && !c.TCG && hostBlock(s.hostInfo) != "" {
		s.status = hostBlock(s.hostInfo)
		return
	}
	if !maintenance && !vault && !clone && action != "migrate" && action != "update" {
		if n, e := diskAvailable(s.home); e == nil {
			if msg := diskWarning(n, action != "fyde" && freshInstall(s.home)); msg != "" && f("space") != "yes" {
				s.status = msg
				return
			}
		}
	}
	file, err := os.CreateTemp(s.logDir, action+"-*.txt")
	if err != nil {
		s.status = err.Error()
		return
	}
	c.Screen = c.resolved()
	if action == "launch" || action == "virgl" {
		c = restoreDisplay(s.home, c)
	}
	if action == "fyde" {
		s.activeScreen = "UEFI · 基础显示"
	} else if action == "launch" || action == "virgl" {
		s.activeScreen = c.Screen
	}
	b, _ := json.Marshal(struct {
		settings
		routing
		RecoverySource, HostFingerprint string
		Target, Label, Point            string
		FydeMode                        string
		FydeSize                        int
		BuildGPU                        bool
	}{c, s.routes, s.recoverySource(), fmt.Sprintf("%x", sha256.Sum256([]byte(s.hostInfo+os.Getenv("PROCESSOR_IDENTIFIER")))), target, f("label"), f("point"), fydeMode, fydeSize, autoGPU || action == "virgl" && f("buildgpu") == "yes"})
	gitRoute := s.routes.GitRoute
	s.logfile = file.Name()
	s.installFault = ""

	s.safeRun = safe
	s.goodPID = 0
	s.activeFyde = action == "fyde"
	s.sharedPID = 0
	s.busy = true
	if action == "virgl" || action == "launch" || action == "fyde" {
		s.startSession()
	}
	s.record("开始 · " + actionName(action))
	s.status = "正在检查 Python 运行环境…"
	go func() {
		py, err := pythonFor(s.home, file, c.China)
		pythonFailed := err != nil
		if err == nil {
			cmd := exec.Command(py, "-I", "-X", "utf8", "-u", "-", action, string(b), file.Name())
			cmd.Stdin = strings.NewReader(workerScript())
			cmd.Dir = s.home
			cmd.Env = append(os.Environ(), "PATH="+filepath.Dir(py)+string(os.PathListSeparator)+os.Getenv("PATH"), "PYTHONIOENCODING=utf-8", "GBOS_GIT_ROUTE="+gitRoute)
			hide(cmd)
			cmd.Stdout = file
			cmd.Stderr = file
			err = cmd.Run()
		}
		if err != nil {
			fmt.Fprintln(file, err)
		}
		file.Close()
		s.mu.Lock()
		defer s.mu.Unlock()
		last := s.progress()
		setup := action == "gpucheck" || action == "install" || action == "launch" || action == "virgl"
		s.rememberGood(last)
		if err == nil && (action == "launch" || action == "virgl") {
			if e := s.recordRun(last, c); e != nil {
				fmt.Println("运行记录未保存", e)
			}
		}
		s.finishSession()
		s.safeRun = false
		s.busy = false
		s.activeFyde = false
		s.activeScreen = ""
		defer notifyTask(err != nil)
		defer func() { s.record(actionName(action) + " · " + s.status) }()
		s.link = nil
		if s.mount != nil {
			s.folderNote = "虚拟机已退出，原目录共享已停止。"
		}
		s.unmount()
		os.Remove(file.Name() + ".power")
		os.Remove(file.Name() + ".json")
		os.Remove(file.Name() + ".control")
		if e, ok := err.(*exec.ExitError); ok && e.ExitCode() == 20 {
			s.status = "已取消下载。"
			if setup {
				s.installFault = "cancel"
			}
			return
		}
		if err != nil {
			s.status = "任务失败。展开活动中的任务日志查看原因，修复后重试。"
			if action == "fyde" {
				switch last.Failure {
				case "network", "checksum", "image":
					s.status = "镜像下载或校验失败。点「更换来源」选择已解压的 .bin 或 .img，再启动安装。"
				case "space":
					s.status = "磁盘空间不足。请先释放空间，已下载的内容会尽量保留。"
				case "unclean":
					s.status = "未收到正常关机确认。下次启动会检查系统盘。"
				case "whpx":
					s.status = "请在 Windows 功能中启用 Windows 虚拟机监控程序平台并重启电脑。"
				}
			}
			if setup {
				s.installFault = last.Failure
				if exit, ok := err.(*exec.ExitError); ok && exit.ExitCode() == 21 {
					s.installFault = "space"
				}
				if pythonFailed {
					s.installFault = "python"
				}
				if s.installFault == "" {
					s.installFault = "unknown"
				}
				s.status = fixFor(s.installFault).Title
			}
			return
		}
		if clone {
			s.status = "副本校验完成，当前目录未切换。请在存储页切换到父目录 " + base + " 进行测试。"
			return
		}
		if action == "migrate" {
			s.changeLocation(base)
			if strings.EqualFold(s.home, target) {
				s.status = "迁移校验完成，已切换到 " + target + "。原目录保留。"
			} else {
				s.status = "已复制到 " + target + "，切换失败：" + s.status
			}
			return
		}
		if vault {
			s.status = vaultStatus[action]
			return
		}
		if (action == "virgl" || action == "launch") && (filesExist(s.home, "prepared/userdata.sleep") || filesExist(s.home, "prepared/userdata-virgl.sleep")) {
			s.status = "已保存休眠状态，再次启动可恢复。"
			return
		}
		if action == "fyde" {
			s.status = map[string]string{"live": "试用结束，本次更改已丢弃。", "disk": "FydeOS 已关机。", "install": "安装环境已退出。完成安装后请点「从系统盘启动」。", "retry": "安装环境已退出，请检查安装结果。"}[fydeMode]
			return
		}
		if action == "gpucheck" && last.SleepProbe != "" {
			s.status = "内核 AVX 与 OpenGL 初始化通过。" + last.SleepProbe + "。实际渲染器请在启动后核实。"
			result := time.Now().Format("2006-01-02 15:04") + " · " + currentVersion + " · " + last.SleepProbe
			if e := writeSettings(s.sleepReportPath(), []byte(result)); e != nil {
				s.status += " 最近自测结果未能保存。"
			}
			return
		}
		s.status = map[string]string{"compact": "磁盘压缩检查完成。", "grow": "Android 数据分区和文件系统扩容成功，已保留扩容前快照。", "expand": "虚拟磁盘已扩容，客体分区未修改。", "repair": "QEMU 已重装并验证。", "rollback": "已恢复适配版本的上游脚本。", "fyde": "FydeOS 试用已结束，临时写入已丢弃。", "gpucheck": "客体内核 AVX 与 OpenGL 初始化通过，实际渲染器仍需核实。", "virgl": "VirGL 虚拟机已退出。", "launch": "虚拟机进程已退出。", "install": "虚拟机已就绪。", "update": "脚本和 QEMU 检查更新完成。"}[action]
	}()
}

// Restore only display values associated with this disk's active sleep key.
// The worker still validates the complete QEMU command and executable.
func restoreDisplay(home string, c settings) settings {
	name := "userdata"
	if !c.SoftwareGPU {
		name += "-virgl"
	}
	base := filepath.Join(home, "prepared", name)
	key := tail(base + ".sleep")
	if len(key) != 64 {
		return c
	}
	var meta struct{ Key, Screen, Backend string }
	if json.Unmarshal([]byte(tail(base+".sleep-display.json")), &meta) != nil || meta.Key != key {
		return c
	}
	switch meta.Screen {
	case "800x450", "854x480", "960x540", "1024x576", "1152x648", "1280x720", "1280x800", "1440x810", "1600x900", "1920x1080", "2560x1440", "3840x2160":
		c.Screen = meta.Screen
	default:
		return c
	}
	if !c.SoftwareGPU && (meta.Backend == "gtk" || meta.Backend == "sdl") {
		c.Backend = meta.Backend
	}
	return c
}
