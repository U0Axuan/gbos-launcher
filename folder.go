package main

import (
	"context"
	"crypto/rand"

	"encoding/base32"
	"fmt"
	"html/template"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"

	"golang.org/x/net/webdav"
)

// Each share owns a separate loopback listener. Its credentials never authorize launcher requests.
func sharePassword() string {
	var key [10]byte
	rand.Read(key[:])
	return strings.ToLower(base32.StdEncoding.EncodeToString(key[:]))
}

type folderShare struct {
	activity                  shareActivity
	Address, Password, Folder string
	Writable                  bool
	pid                       int
	httpd                     *http.Server
	listener                  net.Listener
	root                      *os.Root
	dav                       webdav.Handler
	writes                    sync.Mutex
}

func (s *server) unmount() {
	s.stopBridge()
	for _, m := range append(s.additional, s.mount) {
		if m != nil {
			m.stop()
		}
	}
	s.additional = nil
	s.mount = nil
}
func (m *folderShare) stop() {
	m.listener.Close()
	m.httpd.Close()
	m.writes.Lock()
	m.root.Close()
	m.writes.Unlock()
}
func overlaps(a, b string) bool {
	if b == "" {
		return false
	}
	rel, e := filepath.Rel(a, b)
	return e == nil && (rel == "." || filepath.IsLocal(rel))
}
func (s *server) mountFolder(dir string, writable bool) string {
	t := s.progress()
	if !t.VM || t.PID <= 0 {
		return "请先启动托管虚拟机。"
	}
	if len(s.additional) >= 4 {
		return "最多同时共享五个目录。"
	}
	dir = strings.Trim(strings.TrimSpace(dir), "\"")
	if !localVolume(dir) || !filepath.IsAbs(dir) || strings.HasPrefix(dir, `\\`) {
		return "请选择本机文件夹的完整路径。"
	}
	dir = filepath.Clean(dir)
	for _, existing := range append(append([]*folderShare{}, s.additional...), s.mount) {
		if existing != nil && (overlaps(dir, existing.Folder) || overlaps(existing.Folder, dir)) {
			return "目录已共享或与现有共享重叠。"
		}
	}
	real, e := filepath.EvalSymlinks(dir)
	if e != nil || !strings.EqualFold(real, dir) || filepath.Dir(dir) == dir {
		return "请使用存在的普通文件夹，不支持整盘或链接。"
	}
	home, _ := os.UserHomeDir()
	if exe, err := os.Executable(); err == nil && overlaps(dir, exe) {
		return "请勿共享启动器所在目录。"
	}
	if overlaps(dir, home) {
		return "请选用个人目录下的专用子文件夹。"
	}
	for _, v := range []string{s.home, filepath.Dir(s.logDir), os.Getenv("SystemRoot")} {
		if v != "" && (overlaps(dir, v) || overlaps(v, dir)) {
			return "请勿共享系统、启动器或虚拟机数据目录。"
		}
	}
	root, e := os.OpenRoot(dir)
	if e != nil {
		return "文件夹无法打开，请检查访问权限。"
	}
	var ln net.Listener
	if port := s.favorite(dir).Port; port >= 1024 && port <= 65535 {
		ln, _ = net.Listen("tcp4", fmt.Sprintf("127.0.0.1:%d", port))
	}
	if ln == nil {
		ln, e = net.Listen("tcp4", "127.0.0.1:0")
	}
	if e != nil {
		root.Close()
		return "无法建立本地共享端口。"
	}
	m := &folderShare{Folder: dir, Writable: writable, Password: sharePassword(), Address: fmt.Sprintf("10.0.2.2:%d", ln.Addr().(*net.TCPAddr).Port), listener: ln, root: root, pid: t.PID}
	m.activity.session, _ = newToken()
	m.dav = webdav.Handler{FileSystem: folderFS{root}, LockSystem: webdav.NewMemLS()}
	m.httpd = &http.Server{ReadHeaderTimeout: 5 * time.Second, IdleTimeout: 60 * time.Second, ReadTimeout: 30 * time.Minute, WriteTimeout: 30 * time.Minute, Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		task := s.progress()
		valid := (s.mount == m || slices.Contains(s.additional, m)) && task.VM && task.PID == m.pid
		s.mu.Unlock()
		if !valid {
			http.Error(w, "Offline", 410)
			return
		}
		m.serve(w, r)
	})}
	if s.mount != nil {
		s.additional = append(s.additional, s.mount)
	}
	s.mount = m
	s.startBridge()
	s.folderDraft = dir
	go func() {
		m.httpd.Serve(ln)
		s.mu.Lock()
		defer s.mu.Unlock()
		if s.mount == m {
			s.unmount()
			s.folderNote = "共享服务已停止。"
		}
	}()
	return ""
}

// os.Root confines all operations even if a path is replaced during a request.
type folderFS struct{ root *os.Root }

func relative(name string) string {
	p := strings.TrimPrefix(path.Clean("/"+name), "/")
	if p == "" {
		return "."
	}
	return filepath.FromSlash(p)
}
func (f folderFS) Stat(_ context.Context, n string) (os.FileInfo, error) {
	return f.root.Stat(relative(n))
}
func (f folderFS) OpenFile(_ context.Context, n string, flag int, perm os.FileMode) (webdav.File, error) {
	if flag != os.O_RDONLY {
		return nil, os.ErrPermission
	}
	return f.root.Open(relative(n))
}
func (f folderFS) Mkdir(_ context.Context, n string, p os.FileMode) error {
	return f.root.Mkdir(relative(n), 0755)
}
func (f folderFS) RemoveAll(_ context.Context, n string) error {
	if relative(n) == "." {
		return os.ErrPermission
	}
	return f.root.Remove(relative(n)) // never recursively erase host folders
}
func (f folderFS) Rename(_ context.Context, a, b string) error {
	if relative(a) == "." || relative(b) == "." {
		return os.ErrPermission
	}
	return f.root.Rename(relative(a), relative(b))
}
func (m *folderShare) safe(p string) bool {
	if len(p) > 4096 || strings.Count(p, "/") > 128 || !strings.HasPrefix(p, "/") || strings.ContainsAny(p, "\\:\x00") {
		return false
	}
	prefix := "."
	for _, part := range strings.Split(strings.Trim(p, "/"), "/") {
		if part == "" {
			continue
		}
		if part == "." || part == ".." || strings.HasSuffix(part, ".") || strings.HasSuffix(part, " ") || strings.HasPrefix(part, ".gbos-upload-") {
			return false
		}
		prefix = filepath.Join(prefix, part)
		st, e := m.root.Lstat(prefix)
		if e != nil && !os.IsNotExist(e) || e == nil && !st.IsDir() && !st.Mode().IsRegular() {
			return false
		}
	}
	return true
}
func (m *folderShare) serve(w http.ResponseWriter, r *http.Request) {
	h := w.Header()
	h.Set("Cache-Control", "no-store")
	h.Set("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
	h.Set("X-Content-Type-Options", "nosniff")
	if r.Host != m.Address || r.Header.Get("Origin") != "" && r.Header.Get("Origin") != "http://"+m.Address || r.Header.Get("Sec-Fetch-Site") == "cross-site" {
		http.Error(w, "Forbidden", 403)
		return
	}
	user, pw, ok := r.BasicAuth()
	if !ok || !m.authorize(user, pw) {
		h.Set("WWW-Authenticate", `Basic realm="GBOS"`)
		http.Error(w, "Authentication required", 401)
		return
	}
	tracked := &observedResponse{ResponseWriter: w}
	defer m.finish(r, tracked)
	w = tracked
	if !m.safe(r.URL.Path) {
		http.Error(w, "Forbidden", 403)
		return
	}
	allow := "OPTIONS, HEAD, GET, PROPFIND"
	if m.Writable {
		allow += ", PUT, MKCOL, MOVE, DELETE"
	}
	switch r.Method {
	case "OPTIONS":
		h.Set("DAV", "1")
		h.Set("Allow", allow)
		w.WriteHeader(200)
		return
	case "GET", "HEAD":
		if info, e := m.root.Stat(relative(r.URL.Path)); e == nil && info.IsDir() {
			m.list(w, r)
			return
		}
		h.Set("Content-Disposition", "attachment")
	case "PROPFIND":
		if r.Header.Get("Depth") == "infinity" {
			http.Error(w, "Finite depth required", 403)
			return
		}
		if r.Header.Get("Depth") == "" {
			r.Header.Set("Depth", "1")
		}
		r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	case "PUT", "MKCOL", "MOVE", "DELETE":
		if !m.Writable || relative(r.URL.Path) == "." {
			http.Error(w, "Forbidden", 403)
			return
		}
		m.writes.Lock()
		defer m.writes.Unlock()
		if r.Method == "PUT" {
			m.put(w, r)
			return
		}
		if r.Method == "MOVE" {
			dst, e := url.Parse(r.Header.Get("Destination"))
			if e != nil || dst.Host != "" && dst.Host != m.Address || !m.safe(dst.Path) || relative(dst.Path) == "." {
				http.Error(w, "Invalid destination", 403)
				return
			}
			r.Header.Set("Overwrite", "F")
		}
	default:
		h.Set("Allow", allow)
		http.Error(w, "Unsupported", 405)
		return
	}
	m.dav.ServeHTTP(w, r)
}

// Commit only fully received uploads. A disconnect leaves the original untouched.
func (m *folderShare) put(w http.ResponseWriter, r *http.Request) {
	dest := relative(r.URL.Path)
	st, err := m.root.Stat(dest)
	create := os.IsNotExist(err)
	if !create && (err != nil || !st.Mode().IsRegular()) || r.Header.Get("Content-Range") != "" {
		http.Error(w, "Conflict", 409)
		return
	}
	if !create && r.Header.Get("If-None-Match") == "*" || r.Header.Get("If-Match") != "" {
		http.Error(w, "Precondition failed", 412)
		return
	}
	tmp := filepath.Join(filepath.Dir(dest), ".gbos-upload-"+rand.Text())
	f, e := m.root.OpenFile(tmp, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if e != nil {
		http.Error(w, "Cannot create", 409)
		return
	}
	defer m.root.Remove(tmp)
	n, err := io.Copy(f, r.Body)
	if err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err != nil || closeErr != nil || r.Context().Err() != nil || r.ContentLength >= 0 && n != r.ContentLength {
		http.Error(w, "Incomplete upload", 400)
		return
	}
	if m.root.Rename(tmp, dest) != nil {
		http.Error(w, "Cannot replace", 409)
		return
	}
	if create {
		w.WriteHeader(201)
	} else {
		w.WriteHeader(204)
	}
}

type entry struct{ Link, Name string }

var listing = template.Must(template.New("folder").Parse(`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>GBOS · 共享目录</title><h2>GBOS · 共享目录</h2>{{range .}}<p><a href="{{.Link}}">{{.Name}}</a></p>{{else}}文件夹为空{{end}}`))

func (m *folderShare) list(w http.ResponseWriter, r *http.Request) {
	dir := relative(r.URL.Path)
	files, e := fs.ReadDir(m.root.FS(), filepath.ToSlash(dir))
	if e != nil {
		http.Error(w, "Access denied", 403)
		return
	}
	var rows []entry
	if dir != "." {
		rows = append(rows, entry{(&url.URL{Path: path.Dir(path.Clean(r.URL.Path))}).String(), "↑ 上一级"})
	}
	for _, f := range files {
		name := f.Name()
		target := path.Join(r.URL.Path, name)
		if !m.safe(target) {
			continue
		}
		if f.IsDir() {
			name += "/"
			target += "/"
		}
		rows = append(rows, entry{(&url.URL{Path: target}).String(), name})
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	listing.Execute(w, rows)
}
