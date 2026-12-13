package main

import (
	_ "embed"
	"encoding/json"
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
	CPU, RAM       int
	Screen, Mirror string
	China, Full    bool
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
	c := settings{cpu, ram, f("screen"), strings.TrimSpace(f("mirror")), f("china") == "on", f("full") == "on"}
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
	s.cfg = c
	if action == "save" {
		s.status = "已保存，下一次托管启动生效。"
		return
	}
	if err := os.MkdirAll(s.home, 0700); err != nil {
		s.status = err.Error()
		return
	}
	py, err := exec.LookPath("python.exe")
	if err != nil || strings.Contains(strings.ToLower(py), "\\windowsapps\\") {
		s.status = "请安装 Python 3.10+ 并加入 PATH。"
		return
	}
	cmd := exec.Command(py, "-I", "-X", "utf8", "-u", "-c", manager, action, string(b))
	cmd.Dir = s.home
	hide(cmd)
	file, err := os.CreateTemp(s.logDir, action+"-*.txt")
	if err != nil {
		s.status = err.Error()
		return
	}
	s.logfile = file.Name()
	cmd.Stdout = file
	cmd.Stderr = file
	s.busy = true
	s.status = "任务执行中，请查看下方实时日志。"
	go func() {
		err := cmd.Run()
		file.Close()
		s.mu.Lock()
		defer s.mu.Unlock()
		s.busy = false
		if err != nil {
			s.status = "任务失败，请查看日志后重试。"
			return
		}
		s.status = map[string]string{"launch": "虚拟机进程已退出。", "install": "虚拟机已就绪。", "update": "运行组件检查更新完成。"}[action]
	}()
}
