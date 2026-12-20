package main

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"math/big"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const filesAddress = "10.0.2.2:17835"

type hostBridge struct {
	server          *http.Server
	key, nonce, pin string
	until           time.Time
	tries, pid      int
}

func (s *server) pairFile() string { return s.favoriteFile() + ".pair" }
func (s *server) stopBridge() {
	if b := s.bridge; b != nil {
		s.bridge = nil
		if b.server != nil {
			b.server.Close()
		}
	}
}
func (s *server) startBridge() {
	if s.bridge != nil || s.mount == nil || s.safeRun || s.activeFyde || s.cfg.Offline {
		return
	}
	ln, e := net.Listen("tcp4", "127.0.0.1:17835")
	if e != nil {
		return
	}
	b := &hostBridge{pid: s.mount.pid}
	b.nonce, e = newToken()
	if e != nil {
		ln.Close()
		return
	}
	if key, err := os.ReadFile(s.pairFile()); err == nil && len(key) == 48 {
		b.key = string(key)
	}
	b.server = &http.Server{ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 30 * time.Minute, WriteTimeout: 30 * time.Minute, IdleTimeout: 30 * time.Second, Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { s.filesRequest(b, w, r) })}
	s.bridge = b
	go b.server.Serve(ln)
}
func (s *server) beginPair() {
	s.startBridge()
	b := s.bridge
	if b == nil {
		s.folderNote = "无法连接 Guest Tools，请检查网络或使用 WebDAV。"
		return
	}
	n, e := rand.Int(rand.Reader, big.NewInt(100000000))
	if e != nil {
		return
	}
	b.pin = fmt.Sprintf("%08d", n)
	b.tries = 5
	b.until = time.Now().Add(3 * time.Minute)
}
func (b *hostBridge) code() string {
	if b == nil || b.tries <= 0 || time.Now().After(b.until) {
		return ""
	}
	return b.pin
}
func (b *hostBridge) auth() string {
	h := hmac.New(sha256.New, []byte(b.key))
	h.Write([]byte(b.nonce))
	return "Bearer " + base64.StdEncoding.EncodeToString(h.Sum(nil))
}
func (m *folderShare) docID() string {
	return fmt.Sprintf("pc/%x", sha256.Sum256([]byte(m.Folder)))
}

type hostDoc struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	Dir   bool   `json:"dir"`
	Write bool   `json:"write"`
	Size  int64  `json:"size"`
	Time  int64  `json:"time"`
}

func (s *server) filesRequest(b *hostBridge, w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	if r.Host != filesAddress || r.Header.Get("Origin") != "" || r.Header.Get("Sec-Fetch-Site") == "cross-site" {
		w.WriteHeader(403)
		return
	}
	s.mu.Lock()
	locked := true
	defer func() {
		if locked {
			s.mu.Unlock()
		}
	}()
	t := s.progress()
	if b != s.bridge || s.mount == nil || !t.VM || t.PID != b.pid {
		w.WriteHeader(410)
		return
	}
	if r.Method == "GET" && r.URL.Path == "/" && verifiedTools() {
		s.mu.Unlock()
		locked = false
		w.Header().Set("Content-Type", "application/vnd.android.package-archive")
		w.Header().Set("Content-Disposition", "attachment; filename=GBOS-Guest-Tools.apk")
		w.Write(guestAPK)
		return
	}
	if r.Method == "GET" && r.URL.Path == "/session" {
		io.WriteString(w, b.nonce)
		return
	}
	if r.Method == "POST" && r.URL.Path == "/pair" {
		code := b.code()
		if code == "" {
			w.WriteHeader(403)
			return
		}
		b.tries--
		if !hmac.Equal([]byte(code), []byte(r.Header.Get("X-GBOS-Code"))) {
			w.WriteHeader(403)
			return
		}
		key, err := newToken()
		if err != nil || writeSettings(s.pairFile(), []byte(key)) != nil {
			w.WriteHeader(500)
			return
		}
		b.pin = ""
		b.key = key
		io.WriteString(w, key)
		return
	}
	if b.key == "" || !hmac.Equal([]byte(b.auth()), []byte(r.Header.Get("Authorization"))) {
		w.WriteHeader(401)
		return
	}
	id := r.URL.Query().Get("id")
	shares := append([]*folderShare{s.mount}, s.additional...)
	if id == "pc" && r.Method == "GET" && (r.URL.Path == "/list" || r.URL.Path == "/stat") {
		docs := []hostDoc{{ID: "pc", Name: "我的电脑", Dir: true}}
		if r.URL.Path == "/list" {
			docs = nil
			for _, m := range shares {
				docs = append(docs, hostDoc{ID: m.docID(), Name: filepath.Base(m.Folder), Dir: true, Write: m.Writable})
			}
		}
		s.mu.Unlock()
		locked = false
		json.NewEncoder(w).Encode(docs)
		return
	}
	for _, m := range shares {
		prefix := m.docID()
		if id != prefix && !strings.HasPrefix(id, prefix+"/") {
			continue
		}
		p := strings.TrimPrefix(id, prefix)
		if p == "" {
			p = "/"
		}
		s.mu.Unlock()
		locked = false
		if !m.safe(p) || strings.Contains(p, "//") {
			w.WriteHeader(403)
			return
		}
		if r.Method == "GET" && (r.URL.Path == "/list" || r.URL.Path == "/stat") {
			m.documents(w, id, p, r.URL.Path == "/list")
			return
		}
		if p == "/" || !(r.Method == "GET" && r.URL.Path == "/file" || r.Method == "PUT" && m.Writable && (r.URL.Path == "/file" || r.URL.Path == "/create" || r.URL.Path == "/mkdir")) {
			w.WriteHeader(403)
			return
		}
		switch r.URL.Path {
		case "/create":
			r.Header.Set("If-None-Match", "*")
		case "/mkdir":
			r.Method = "MKCOL"
		case "/file":
			if info, err := m.root.Stat(relative(p)); err != nil || !info.Mode().IsRegular() {
				w.WriteHeader(404)
				return
			}
		}
		r.URL.Path = p
		r.URL.RawPath = ""
		r.URL.RawQuery = ""
		r.Host = m.Address
		r.SetBasicAuth("gbos", m.snapshot().Password)
		m.serve(w, r)
		return
	}
	w.WriteHeader(404)
}
func (m *folderShare) documents(w http.ResponseWriter, id, p string, list bool) {
	info, e := m.root.Stat(relative(p))
	if e != nil {
		w.WriteHeader(404)
		return
	}
	doc := func(key string, st os.FileInfo) hostDoc {
		name := st.Name()
		if key == m.docID() {
			name = filepath.Base(m.Folder)
		}
		return hostDoc{key, name, st.IsDir(), m.Writable, st.Size(), st.ModTime().UnixMilli()}
	}
	docs := []hostDoc{doc(id, info)}
	if list {
		f, err := m.root.Open(relative(p))
		if err != nil {
			w.WriteHeader(404)
			return
		}
		defer f.Close()
		entries, err := f.ReadDir(10001)
		if len(entries) > 10000 || err != nil && err != io.EOF {
			w.WriteHeader(413)
			return
		}
		docs = []hostDoc{}
		for _, entry := range entries {
			if !m.safe(strings.TrimSuffix(p, "/") + "/" + entry.Name()) {
				continue
			}
			if st, err := entry.Info(); err == nil {
				docs = append(docs, doc(id+"/"+entry.Name(), st))
			}
		}
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(docs)
}
