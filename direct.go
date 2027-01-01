package main

import (
	"bytes"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

var directName = regexp.MustCompile(`^[\p{L}\p{N}_][\p{L}\p{N}_. -]{0,119}$`)

func (s *server) directTransfer(w http.ResponseWriter, r *http.Request) {
	if r.Header.Get("Origin") != "http://"+s.host {
		http.Error(w, "来源错误", 403)
		return
	}
	pid := r.URL.Query().Get("pid")
	s.mu.Lock()
	task := s.progress()
	allowed := s.busy && !s.safeRun && !s.activeFyde && (task.ADBDirect || s.cfg.DirectFiles && task.ADBStatus == "") && !task.ADBBusy && task.VM && task.PID > 0 && fmt.Sprint(task.PID) == pid
	log := s.logfile
	s.mu.Unlock()
	if !allowed {
		http.Error(w, "请先在活动中启用或修复 ADB，等待连接完成", 409)
		return
	}
	var p parcel
	var err error
	mode := r.URL.Query().Get("mode")
	report := mode == "frames" || mode == "foreground" || mode == "report" || mode == "trialTerminal" || mode == "trialRoyale"
	if report || mode == "console" {
		p = parcel{Name: "report", data: []byte("report")}
	} else if mode == "tools" {
		if !verifiedTools() {
			http.Error(w, "工具包校验失败", 500)
			return
		}
		p = parcel{Name: "GBOS-Guest-Tools.apk", data: guestAPK}
	} else {
		p, err = receive(w, r)
	}
	if mode == "install" && verifiedTools() && bytes.Equal(p.data, guestAPK) {
		mode = "tools"
	}
	if err != nil || len(p.data) == 0 || !directName.MatchString(p.Name) || strings.HasSuffix(p.Name, ".") || strings.HasSuffix(p.Name, " ") {
		http.Error(w, "请选择 32 MiB 以内的文件，文件名仅支持文字、数字、空格、点和横线、下划线", 400)
		return
	}

	if mode != "console" && !report && mode != "tools" && mode != "push" && !(mode == "install" && strings.EqualFold(filepath.Ext(p.Name), ".apk")) {
		http.Error(w, "操作无效", 400)
		return
	}
	base := log + ".inbox"
	dir, err := os.MkdirTemp(filepath.Dir(log), "transfer-")
	if err != nil {
		http.Error(w, "无法暂存文件", 500)
		return
	}
	defer os.RemoveAll(dir)
	if os.WriteFile(filepath.Join(dir, "payload"), p.data, 0600) != nil || os.WriteFile(filepath.Join(dir, "request"), []byte(pid+"\n"+mode+"\n"+p.Name), 0600) != nil {
		http.Error(w, "暂存失败", 500)
		return
	}
	s.mu.Lock()
	if !s.busy || s.logfile != log || s.progress().PID != task.PID || os.Rename(dir, base) != nil {
		s.mu.Unlock()
		http.Error(w, "当前会话已变化或正忙", 409)
		return
	}
	s.mu.Unlock()
	defer os.RemoveAll(base)
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(120 * time.Second))
	for i := 0; i < 400; i++ {
		if res, e := os.ReadFile(filepath.Join(base, "result")); e == nil && len(res) > 0 {
			w.Header().Set("Content-Type", "text/plain; charset=utf-8")
			if !(mode == "console" && strings.HasPrefix(string(res), "已请求打开") || report && strings.HasPrefix(string(res), "Android 诊断") || mode == "tools" && strings.HasPrefix(string(res), "Guest Tools 已安装并打开") || mode == "push" && strings.HasPrefix(string(res), "已校验 · ") || mode == "install" && string(res) == "APK 已安装") {
				w.WriteHeader(http.StatusBadGateway)
			}
			w.Write(res)
			return
		}
		if _, e := os.Stat(base); os.IsNotExist(e) {
			http.Error(w, "会话已结束", 409)
			return
		}
		time.Sleep(250 * time.Millisecond)
	}
	http.Error(w, "未获得传输结果，请核实 ADB 授权及客体状态", 504)
}
