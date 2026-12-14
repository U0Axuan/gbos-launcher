package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

const bookmarkLimit = 5

type favorite struct {
	Path string
	Port int
}

func (s *server) favoriteFile() string {
	key := sha256.Sum256([]byte(strings.ToLower(filepath.Clean(s.home))))
	return filepath.Join(filepath.Dir(s.logDir), fmt.Sprintf("folders-%x.json", key[:12]))
}
func (s *server) favorites() []favorite {
	data, e := os.ReadFile(s.favoriteFile())
	var items []favorite
	if e != nil || len(data) > 1<<20 || json.Unmarshal(data, &items) != nil || len(items) > bookmarkLimit {
		return nil
	}
	return items
}
func (s *server) favorite(dir string) favorite {
	for _, v := range s.favorites() {
		if strings.EqualFold(dir, v.Path) {
			return v
		}
	}
	return favorite{}
}
func (s *server) saveFavorite(item favorite, forget bool) string {
	list := []favorite{}
	if !forget {
		list = append(list, item)
	}
	for _, v := range s.favorites() {
		if !strings.EqualFold(v.Path, item.Path) {
			list = append(list, v)
		}
	}
	if len(list) > bookmarkLimit {
		return "共享已开启。常用目录已满，移除一项后可重新收藏。"
	}
	file := s.favoriteFile()
	if len(list) == 0 {
		if e := os.Remove(file); e != nil && !os.IsNotExist(e) {
			return "移除失败，请检查配置目录权限。"
		}
		return ""
	}
	data, _ := json.Marshal(list)
	f, e := os.CreateTemp(filepath.Dir(file), ".folders-*")
	if e != nil {
		return "无法保存常用目录，请检查配置目录权限。"
	}
	defer os.Remove(f.Name())
	_, e = f.Write(data)
	if f.Close() != nil || e != nil || os.Rename(f.Name(), file) != nil {
		return "常用目录写入失败，原配置未变。"
	}
	return ""
}

type shareActivity struct {
	mu              sync.Mutex
	active, success int
	last            time.Time
	method          string
	session         string
}
type shareView struct {
	Address, Folder, Password, Session, State, Last, Operation string
	Active, Success                                            int
	Writable                                                   bool
}

func (m *folderShare) snapshot() *shareView {
	a := &m.activity
	a.mu.Lock()
	defer a.mu.Unlock()
	v := &shareView{Address: m.Address, Folder: m.Folder, Password: m.Password, Session: a.session, Writable: m.Writable, Active: a.active, Success: a.success, Operation: a.method, State: "等待首次访问"}
	if !a.last.IsZero() {
		v.Last = a.last.Format("01-02 15:04:05")
		v.State = "暂时空闲"
		if time.Since(a.last) < time.Minute {
			v.State = "最近有访问"
		}
	}
	if a.active > 0 {
		v.State = "正在处理请求"
	}
	return v
}
func (m *folderShare) rotate() bool {
	a := &m.activity
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.active != 0 {
		return false
	}
	m.Password = sharePassword()
	a.session, _ = newToken()
	a.success, a.last, a.method = 0, time.Time{}, ""
	return true
}

// Count only authenticated, completed file operations. Don't retain client paths.
type observedResponse struct {
	http.ResponseWriter
	status int
}

func (w *observedResponse) WriteHeader(n int) {
	if w.status == 0 {
		w.status = n
	}
	w.ResponseWriter.WriteHeader(n)
}
func (w *observedResponse) Write(b []byte) (int, error) {
	if w.status == 0 {
		w.status = 200
	}
	n, e := w.ResponseWriter.Write(b)
	if e != nil {
		w.status = 500
	}
	return n, e
}
func (m *folderShare) authorize(user, pw string) bool {
	a := &m.activity
	a.mu.Lock()
	defer a.mu.Unlock()
	if user != "gbos" || subtle.ConstantTimeCompare([]byte(pw), []byte(m.Password)) != 1 {
		return false
	}
	a.active++
	return true
}
func (m *folderShare) finish(r *http.Request, w *observedResponse) {
	a := &m.activity
	a.mu.Lock()
	defer a.mu.Unlock()
	a.active--
	if w.status < 200 || w.status >= 300 || r.Context().Err() != nil {
		return
	}
	label := map[string]string{"GET": "读取", "PROPFIND": "查询目录", "PUT": "写入", "DELETE": "删除", "MOVE": "移动", "MKCOL": "创建目录"}[r.Method]
	if label != "" {
		a.method = label
		a.last = time.Now()
		a.success++
	}
}
