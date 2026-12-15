package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

type sessionRecord struct {
	Log, Home  string
	Fyde, Safe bool
}

func (s *server) startSession() {
	b, _ := json.Marshal(sessionRecord{filepath.Base(s.logfile), s.home, s.activeFyde, s.safeRun})
	if writeSettings(s.profileFile("session.json"), b) != nil {
		s.record("会话恢复记录未保存")
	}
}
func (s *server) finishSession() {
	os.Remove(s.profileFile("session.json"))
	if s.logfile != "" {
		os.RemoveAll(s.logfile + ".inbox")
	}
	for _, suffix := range []string{".frame", ".png", ".power", ".viewing"} {
		os.Remove(s.logfile + suffix)
	}
}
func (s *server) reconnect() {
	b, e := os.ReadFile(s.profileFile("session.json"))
	var rec sessionRecord
	if e != nil || json.Unmarshal(b, &rec) != nil || rec.Home != s.home || filepath.Base(rec.Log) != rec.Log || !strings.HasSuffix(rec.Log, ".txt") {
		return
	}
	path := filepath.Join(s.logDir, rec.Log)
	recent := func() bool {
		info, e := os.Stat(path + ".json")
		return e == nil && time.Since(info.ModTime()) < 12*time.Second
	}
	if !recent() {
		return
	}
	s.logfile = path
	s.busy = true
	if t := s.progress(); !t.VM || t.PID <= 0 {
		s.busy = false
		return
	}
	s.activeFyde = rec.Fyde
	s.safeRun = rec.Safe
	s.status = "已重新连接运行中的虚拟机"
	go func() {
		for recent() {
			time.Sleep(time.Second)
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		if s.logfile != path {
			return
		}
		s.busy = false
		s.activeFyde = false
		s.safeRun = false
		s.unmount()
		s.link = nil
		s.finishSession()
		s.status = "会话已结束或心跳中断，请检查虚拟机窗口后再启动。"
	}()
}
func (s *server) frame(w http.ResponseWriter, r *http.Request) {
	s.mu.Lock()
	t := s.progress()
	path := s.logfile + ".png"
	s.mu.Unlock()
	if !t.VM || !t.Preview || strconv.Itoa(t.PID) != r.URL.Query().Get("pid") {
		http.NotFound(w, r)
		return
	}
	// Only a visible preview requests frames. Expire a reader that disappeared.
	if !r.URL.Query().Has("save") {
		_ = os.WriteFile(strings.TrimSuffix(path, ".png")+".viewing", nil, 0600)
	}
	f, e := os.Open(path)
	if e != nil {
		http.NotFound(w, r)
		return
	}
	defer f.Close()
	info, e := f.Stat()
	if e != nil || info.Size() > 64<<20 {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", "image/png")
	if r.URL.Query().Has("save") {
		w.Header().Set("Content-Disposition", "attachment; filename=GBOS-screen.png")
	}
	http.ServeContent(w, r, "screen.png", info.ModTime(), f)
}
func (s *server) lastGood() string {
	return filepath.Join(s.home, fmt.Sprintf(".working-%t.json", s.cfg.SoftwareGPU))
}
func (s *server) restoreGood() {
	b, e := os.ReadFile(s.lastGood())
	c, ok := parseConfig(b)
	if e != nil || !ok || c.SoftwareGPU != s.cfg.SoftwareGPU {
		s.status = "当前盘尚无确认进入桌面的配置记录。"
		return
	}
	c.China, c.Mirror, c.AutoCheck = s.cfg.China, s.cfg.Mirror, s.cfg.AutoCheck
	c.DirectFiles = false
	c.AutoShare, c.Battery, c.ProbeRenderer, c.Discard = false, false, false, false
	if s.saveConfig(c) != nil {
		s.status = "未能恢复配置"
		return
	}
	s.cfg = c
	s.status = "已恢复最近进入桌面的配置。共享、ADB 和临时写入保持关闭。"
}
func (s *server) rememberGood(t transfer) {
	if !t.Desktop || s.activeFyde || s.safeRun || s.goodPID == t.PID || t.PID < 1 {
		return
	}
	c := s.cfg
	c.Mirror = ""
	b, _ := json.Marshal(c)
	if writeSettings(s.lastGood(), b) == nil {
		s.goodPID = t.PID
	}
}
