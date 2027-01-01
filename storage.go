package main

import (
	"archive/zip"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

const gib = 1 << 30

func (s *server) locationFile() string { return s.profileFile("location.json") }
func (s *server) restoreLocation() {
	s.original = s.home
	b, e := os.ReadFile(s.locationFile())
	var p string
	if e == nil && json.Unmarshal(b, &p) == nil && localPath(p) {
		s.home = p
	}
}
func localPath(p string) bool {
	return filepath.IsAbs(p) && !strings.HasPrefix(p, `\\`) && filepath.Dir(p) != p && filepath.Clean(p) == p
}
func (s *server) changeLocation(input string) {
	base := strings.Trim(strings.TrimSpace(input), `"`)
	p := s.original
	if base != "" {
		if !filepath.IsAbs(base) || strings.HasPrefix(base, `\\`) {
			s.status = "请填写本机绝对路径，例如 D:\\VirtualMachines。"
			return
		}
		p = filepath.Join(base, "GBOS Launcher", "VM")
	}
	if !localPath(p) || s.conflicts(p) {
		s.status = "目录无效。"
		return
	}
	if !strings.EqualFold(p, s.home) {
		if entries, e := os.ReadDir(p); e == nil && len(entries) > 0 {
			if !(len(entries) == 1 && entries[0].Name() == ".busy") && !filesExist(p, ".version", "install.ps1", "launcher/launch_googlebook.py") {
				s.status = "目标目录已有其他文件，请选择空目录。"
				return
			}
		} else if e != nil && !os.IsNotExist(e) {
			s.status = e.Error()
			return
		}
		if e := os.MkdirAll(p, 0700); e != nil {
			s.status = e.Error()
			return
		}
		f, e := os.CreateTemp(p, ".write-test-")
		if e != nil {
			s.status = "目录不可写，请更换位置。"
			return
		}
		f.Close()
		os.Remove(f.Name())
		b, _ := json.Marshal(p)
		file := s.locationFile()
		if os.WriteFile(file+".tmp", b, 0600) != nil || os.Rename(file+".tmp", file) != nil {
			s.status = "无法保存目录。"
			return
		}
		s.home = p
		s.folderDraft, s.folderNote = "", ""
		s.logfile = ""
		s.installFault = ""
	}
	s.status = "已选用 " + p + "。旧位置的数据保持原样。"
}
func diskAvailable(p string) (uint64, error) {
	if !localPath(p) {
		return 0, fmt.Errorf("无效路径")
	}
	for {
		if _, e := os.Stat(p); e == nil || !os.IsNotExist(e) || filepath.Dir(p) == p {
			break
		}
		p = filepath.Dir(p)
	}
	return freeSpace(p)
}
func diskWarning(available uint64, fresh bool) string {
	if fresh && available < 40*gib {
		return fmt.Sprintf("当前磁盘仅剩 %.1f GiB，首次安装建议至少 40 GiB。请切换位置或确认继续。", float64(available)/gib)
	}
	return ""
}
func freshInstall(p string) bool {
	if prepared(p) {
		return false
	}
	for _, n := range []string{"downloads/ruby-recovery.zip", "downloads/ruby-recovery.raw", "prepared/base.qcow2"} {
		if f, e := os.Stat(filepath.Join(p, n)); e == nil && f.Size() > 0 {
			return false
		}
	}
	return true
}
func (s *server) storage(v *view) {
	if !s.busy {
		v.RecentRuns = s.recentRuns()
	}
	v.LastSleepProbe = tail(s.sleepReportPath())
	v.Space = "无法读取"
	if v.Machine.Image != "" {
		v.DiskTotal, v.DiskFile = qcowCapacity(filepath.Join(s.home, "fyde-system.qcow2"))
	}
	if v.Machine.Image == "" {
		folder := filepath.Join(s.home, "prepared")
		v.HasBase = filesExist(folder, "base.qcow2")
		if v.HasBase {
			if b, e := os.ReadFile(filepath.Join(folder, "userdata-gib")); e == nil {
				if n, e := strconv.Atoi(string(b)); e == nil && allowedDataSize(n) {
					v.DataCreated = fmt.Sprintf("%d GiB", n)
				}
			}
			disk := "userdata-virgl.qcow2"
			if s.cfg.SoftwareGPU {
				disk = "userdata.qcow2"
			}
			v.DiskTotal, v.DiskFile = qcowCapacity(filepath.Join(folder, disk))
		}
	}
	if n, e := diskAvailable(s.home); e == nil {
		v.Space = fmt.Sprintf("%.1f GiB", float64(n)/gib)
		v.Warning = diskWarning(n, v.Machine.Image == "" && freshInstall(s.home))
	}
	v.Qemu = "将自动安装 QEMU " + qemuVersion
	if filesExist(filepath.Join(s.home, qemuDir), "qemu-img.exe", "qemu-system-x86_64.exe", ".gbos-source") {
		v.Qemu = "已安装 QEMU " + qemuVersion
	}
}
func (s *server) diagnose() {
	v := view{}
	s.storage(&v)
	version, _ := os.ReadFile(filepath.Join(s.home, ".version"))
	if len(version) > 10 {
		version = version[:10]
	}
	summary := map[string]any{"launcher": title, "host": s.runtimeInfo(), "runtime": string(version), "qemu": v.Qemu, "free": v.Space, "cores": s.cfg.CPU, "memory_GiB": s.cfg.RAM, "screen": s.cfg.Screen, "china": s.cfg.China, "custom_mirror": s.cfg.Mirror != "", "base_disk": prepared(s.home), "kernel": filesExist(s.home, "prepared/kernel"), "initrd": filesExist(s.home, "prepared/initrd.gz"), "userdata": filesExist(s.home, "prepared/userdata.qcow2")}
	if v.LastSleepProbe != "" {
		summary["last_sleep_probe"] = v.LastSleepProbe
	}
	if len(v.RecentRuns) > 0 {
		summary["recent_runs"] = v.RecentRuns
	}
	summary["qemu_img_local"] = filesExist(s.home, qemuDir+"/qemu-img.exe")
	summary["disk_check_pending"] = filesExist(s.home, "prepared/.unclean")
	summary["virgl_disk_check_pending"] = filesExist(s.home, "prepared/.unclean-virgl")
	summary["virgl_user_disk"] = filesExist(s.home, "prepared/userdata-virgl.qcow2")
	summary["software_graphics"] = s.cfg.SoftwareGPU
	summary["memory_warning"] = memoryWarning(s.cfg.RAM)
	summary["disk_thread_requested"] = s.cfg.DiskThread
	summary["virgl_720_cap"] = s.cfg.VirGL720
	summary["tcg"] = s.cfg.TCG
	summary["standard_xsave"] = s.cfg.StandardXSAVE && !s.cfg.TCG
	summary["audio_disabled"] = s.cfg.NoAudio
	if fix := fixFor(s.installFault); fix.Title != "" {
		summary["failure"] = s.installFault
		summary["failure_title"] = fix.Title
	}
	data, _ := json.MarshalIndent(summary, "", "  ")
	f, e := os.CreateTemp(s.logDir, "GBOS-diagnostic-*.json")
	if e == nil {
		_, e = f.Write(data)
		if closeErr := f.Close(); e == nil {
			e = closeErr
		}
	}
	if e != nil {
		s.status = "生成失败 " + e.Error()
		return
	}
	s.report = f.Name()
	s.status = "诊断报告已生成。"
}

// Export known event names only. Never include arbitrary guest lines, paths or keys.
func (s *server) bundle() {
	s.report = ""
	s.diagnose()
	if s.report == "" {
		return
	}
	summary, e := os.ReadFile(s.report)
	if e != nil {
		return
	}
	var history []map[string]bool
	dir := filepath.Join(s.home, "prepared", "logs")
	entries, _ := os.ReadDir(dir)
	for i := len(entries) - 1; i >= 0 && len(history) < 8; i-- {
		item := entries[i]
		if !item.IsDir() || !strings.HasPrefix(item.Name(), "gbos-") {
			continue
		}
		flags := map[string]bool{}
		for _, name := range []string{"serial.log", "qemu.log"} {
			data := strings.ToLower(tail(filepath.Join(dir, item.Name(), name)))
			for _, tag := range []string{"kernel panic", "xsave consistency problem", "trap invalid opcode", "failed to initialize whpx", "virtio_gpu", "+virgl", "surfaceflinger", "bootanim", "sys.boot_completed=1", "llvmpipe", "swiftshader", "opengl", "display output is not active", "reboot: power down"} {
				if strings.Contains(data, tag) {
					flags[tag] = true
				}
			}
		}
		history = append(history, flags)
	}
	signs, _ := json.MarshalIndent(history, "", "  ")
	f, e := os.CreateTemp(s.logDir, "GBOS-support-*.zip")
	if e != nil {
		s.status = "创建诊断包失败"
		return
	}
	z := zip.NewWriter(f)
	for name, data := range map[string][]byte{"summary.json": summary, "boot-signals.json": signs} {
		w, err := z.Create(name)
		if err != nil {
			e = err
			break
		}
		if _, e = w.Write(data); e != nil {
			break
		}
	}
	ze, fe := z.Close(), f.Close()
	if e != nil || ze != nil || fe != nil {
		os.Remove(f.Name())
		s.status = "写入诊断包失败"
		return
	}
	s.report = f.Name()
	s.status = "已生成脱敏诊断包，最多包含八次启动的事件标记。"
}

func allowedDataSize(n int) bool { return n == 16 || n == 32 || n == 64 || n == 128 || n == 256 }
func (c settings) InitialGiB() int {
	if allowedDataSize(c.DataGiB) {
		return c.DataGiB
	}
	return 16
}
func qcowCapacity(path string) (string, string) {
	info, e := os.Lstat(path)
	if e != nil || !info.Mode().IsRegular() {
		return "", ""
	}
	f, e := os.Open(path)
	if e != nil {
		return "", ""
	}
	defer f.Close()
	var buf [32]byte
	if _, e = io.ReadFull(f, buf[:]); e != nil || string(buf[:4]) != "QFI\xfb" {
		return "", ""
	}
	version := binary.BigEndian.Uint32(buf[4:8])
	n := binary.BigEndian.Uint64(buf[24:])
	if (version != 2 && version != 3) || n == 0 || n > 2048*gib {
		return "", ""
	}
	return fmt.Sprintf("%.1f GiB", float64(n)/gib), fmt.Sprintf("%.2f GiB", float64(info.Size())/gib)
}
