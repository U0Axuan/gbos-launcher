package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

type transfer struct {
	Stage, Source  string
	Done, Total    int64
	Speed          float64
	Active, Paused bool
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
	case "settings", "tasks", "tools", "storage", "maintenance":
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
	v.Task = s.progress()
	if v.Task.Stage != "" {
		v.Status = v.Task.Stage
	}
	if strings.Contains(s.hostInfo, "未找到 Python") {
		if filesExist(filepath.Dir(portable(s.home)), "python.exe") {
			v.Info = strings.Split(s.hostInfo, "未找到 Python")[0] + "便携 Python " + pythonVersion
		} else {
			v.Info = strings.Split(s.hostInfo, "未找到 Python")[0] + "首次安装将自动获取 Python"
		}
	}
	if file, err := os.Stat(filepath.Join(s.home, "downloads", "ruby-recovery.part")); err == nil {
		v.Cache = fmt.Sprintf("%.1f MiB", float64(file.Size())/1048576)
	}
}
