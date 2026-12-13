package main

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
)

//go:embed manager.py
var manager string

type settings struct {
	CPU, RAM               int
	Screen, Mirror         string
	China, Full, AutoCheck bool
}

func (c settings) valid() bool {
	u, e := url.Parse(c.Mirror)
	return c.CPU >= 1 && c.CPU <= 32 && c.RAM >= 2 && c.RAM <= 64 &&
		(c.Screen == "1280x800" || c.Screen == "1600x900" || c.Screen == "1920x1080") &&
		(c.Mirror == "" || (e == nil && u.Scheme == "https" && u.Hostname() != "" && u.User == nil && len(c.Mirror) <= 2048))
}
func (s *server) configPath() string { return filepath.Join(filepath.Dir(s.logDir), "settings.json") }
func (s *server) loadConfig() {
	b, _ := os.ReadFile(s.configPath())
	if json.Unmarshal(b, &s.cfg) != nil || !s.cfg.valid() {
		s.cfg = settings{CPU: 4, RAM: 6, Screen: "1280x800", China: true}
	}
}
func (s *server) manage(r *http.Request) {
	f := r.PostForm.Get
	action := f("act")
	cpu, _ := strconv.Atoi(f("cpu"))
	ram, _ := strconv.Atoi(f("ram"))
	c := settings{cpu, ram, f("screen"), strings.TrimSpace(f("mirror")), f("china") == "on", f("full") == "on", f("autocheck") == "on"}
	if action != "save" {
		c = s.cfg
	}
	if !c.valid() {
		s.status = "请检查硬件参数和 HTTPS 镜像地址。"
		return
	}
	if action != "save" && f("trust") != "yes" {
		s.status = "首次使用请确认信任上游组件。"
		return
	}
	b, _ := json.Marshal(c)
	p := s.configPath()
	if os.WriteFile(p+".tmp", b, 0600) != nil || os.Rename(p+".tmp", p) != nil {
		s.status = "配置保存失败"
		return
	}
	if c.Mirror != s.cfg.Mirror || c.China != s.cfg.China {
		s.routes = routing{}
		s.samples = nil
	}
	s.cfg = c
	if action == "save" {
		s.status = "已保存，下一次托管启动生效。"
		return
	}
	if err := os.MkdirAll(s.home, 0700); err != nil {
		s.status = err.Error()
		return
	}
	if action != "update" && strings.Contains(s.hostInfo, "WHPX 未启用") {
		s.status = "请在 Windows 功能中启用 Windows Hypervisor Platform 并重启。"
		return
	}
	if action != "update" {
		if n, e := diskAvailable(s.home); e == nil {
			if msg := diskWarning(n, freshInstall(s.home)); msg != "" && f("space") != "yes" {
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
	b, _ = json.Marshal(struct {
		settings
		routing
	}{c, s.routes})
	s.logfile = file.Name()

	s.busy = true
	s.status = "任务执行中，请查看下方实时日志。"
	go func() {
		py, err := pythonFor(s.home, file)
		if err == nil {
			cmd := exec.Command(py, "-I", "-X", "utf8", "-u", "-c", manager, action, string(b), file.Name())
			cmd.Dir = s.home
			cmd.Env = append(os.Environ(), "PATH="+filepath.Dir(py)+string(os.PathListSeparator)+os.Getenv("PATH"), "PYTHONIOENCODING=utf-8")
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
		s.busy = false
		os.Remove(file.Name() + ".json")
		os.Remove(file.Name() + ".control")
		if e, ok := err.(*exec.ExitError); ok && e.ExitCode() == 20 {
			s.status = "已取消。再次安装会尝试续传恢复镜像。"
			return
		}
		if err != nil {
			s.status = "任务失败，请查看日志后重试。"
			return
		}
		s.status = map[string]string{"launch": "虚拟机进程已退出。", "install": "虚拟机已就绪。", "update": "运行组件检查更新完成。"}[action]
	}()
}
