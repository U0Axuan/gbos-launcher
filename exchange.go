package main

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	_ "embed"
	"encoding/base32"
	"fmt"
	"io"
	"mime"
	"net"
	"net/http"
	"path/filepath"
	"strings"
	"time"
)

//go:embed assets/GBOS-Guest-Tools.apk
var guestAPK []byte

func verifiedTools() bool {
	return fmt.Sprintf("%x", sha256.Sum256(guestAPK)) == "35f52879fcccb13460d0ac09207c43b68e4d08de050e64e073c851ac26d158b1"
}

const maxPackage = 32 << 20
const exchangeTTL = 10 * time.Minute

type parcel struct {
	Name, Text, Size string
	data             []byte
}
type exchange struct {
	clip    *clipSession
	key     string
	pid     int
	expires time.Time
	sent    [2]parcel
}
type exchangeView struct {
	SyncStatus           string
	Images               bool
	Sync                 bool
	SyncKey              string
	URL, Until, Endpoint string
	Inbox, Outbox        parcel
	Guest                bool
}

func (s *server) guestHost() string {
	_, port, _ := net.SplitHostPort(s.host)
	return net.JoinHostPort("10.0.2.2", port)
}
func (s *server) validExchange() bool {
	x := s.link
	if x == nil {
		return false
	}
	if !time.Now().Before(x.expires) {
		s.link = nil
		return false
	}
	task := s.progress()
	if !task.VM || task.PID != x.pid {
		if task.PID != 0 && task.PID != x.pid {
			s.link = nil
		}
		return false
	}
	return true
}
func (s *server) exchangeData(guest bool) exchangeView {
	if !s.validExchange() {
		return exchangeView{}
	}
	x := s.link
	ep := "/" + s.token
	url := "http://" + s.guestHost() + "/" + x.key
	side := 0
	if guest {
		side = 1
		ep = "/" + x.key
		url = ""
	}
	status := ""
	if !guest && x.clip != nil {
		c := x.clip
		switch {
		case c.seen.IsZero():
			status = "等待 Guest Tools 开启同步"
		case time.Since(c.seen) > 6*time.Second:
			status = "未收到近期请求，请打开 Guest Tools 或显示 GBOS 键盘"
		case c.peerImages:
			status = "客体已连接 · 文字和图片"
		case c.images:
			status = "客体已连接 · 仅文字（客体未开启图片）"
		default:
			status = "客体已连接 · 仅文字"
		}
		if c.notice != "" {
			status += " · " + c.notice
		}
	}
	return exchangeView{SyncStatus: status, Images: !guest && x.clip != nil && x.clip.images, SyncKey: x.key, Sync: !guest && x.clip != nil, URL: url, Endpoint: ep, Until: x.expires.Format("15:04:05"), Guest: guest, Inbox: x.sent[1-side], Outbox: x.sent[side]}
}
func (s *server) startLink() error {
	task := s.progress()
	if !task.VM || task.PID <= 0 {
		return fmt.Errorf("请先启动托管虚拟机")
	}
	var bytes [10]byte
	if _, err := rand.Read(bytes[:]); err != nil {
		return err
	}
	key := strings.ToLower(base32.StdEncoding.EncodeToString(bytes[:]))
	x := &exchange{key: key, pid: task.PID, expires: time.Now().Add(exchangeTTL)}
	s.link = x
	time.AfterFunc(exchangeTTL, func() {
		s.mu.Lock()
		defer s.mu.Unlock()
		if s.link != nil && s.link.key == key {
			s.link = nil
		}
	})
	return nil
}

func receive(w http.ResponseWriter, r *http.Request) (parcel, error) {
	r.Body = http.MaxBytesReader(w, r.Body, maxPackage+(64<<10))
	reader, err := r.MultipartReader()
	if err != nil {
		return parcel{}, err
	}
	p, err := reader.NextPart()
	if err != nil {
		return parcel{}, err
	}
	defer p.Close()
	if p.FormName() == "text" {
		b, e := io.ReadAll(io.LimitReader(p, 65537))
		if e == nil && len(b) > 0 && len(b) <= 65536 {
			return parcel{Text: string(b), Size: fmt.Sprintf("%d B", len(b))}, nil
		}
	} else if p.FormName() == "file" {
		name := filepath.Base(strings.ReplaceAll(p.FileName(), `\`, "/"))
		if name != "." && name != ".." && name != "/" && len(name) <= 255 {
			b, e := io.ReadAll(io.LimitReader(p, maxPackage+1))
			if e == nil && len(b) <= maxPackage {
				return parcel{Name: name, data: b, Size: fmt.Sprintf("%.1f KiB", float64(len(b))/1024)}, nil
			}
		}
	}
	return parcel{}, fmt.Errorf("内容为空或超出限制")
}

// Guest requests are authenticated independently of the launcher control URL.
func (s *server) exchangeHTTP(w http.ResponseWriter, r *http.Request, guest bool) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Referrer-Policy", "same-origin")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
	if r.Method != http.MethodGet && r.Method != http.MethodPost {
		http.Error(w, "Method", 405)
		return
	}
	op := r.URL.Query().Get("exchange")
	if r.Method == http.MethodPost && r.Header.Get("Origin") != "http://"+r.Host {
		http.Error(w, "Forbidden", 403)
		return
	}
	s.mu.Lock()
	if guest && (s.link == nil || subtle.ConstantTimeCompare([]byte(r.URL.Path), []byte("/"+s.link.key)) != 1) {
		s.mu.Unlock()
		http.NotFound(w, r)
		return
	}
	if !guest && r.Method == http.MethodPost && (op == "open" || op == "close") {
		if op == "open" {
			if e := s.startLink(); e != nil {
				s.mu.Unlock()
				http.Error(w, e.Error(), 409)
				return
			}
		} else {
			s.link = nil
		}
		s.mu.Unlock()
		http.Redirect(w, r, r.URL.Path+"?tab=share", 303)
		return
	}
	x := s.link
	v := s.exchangeData(guest)
	if v.Endpoint != "" && !guest && r.Method == "POST" && (op == "clip-on" || op == "clip-images" || op == "clip-off") {
		if op == "clip-off" {
			x.clip = nil
		} else {
			board := desktopClipboard()
			if board == nil || r.URL.Query().Get("key") != x.key || s.activeFyde {
				s.mu.Unlock()
				http.Error(w, "请在 Windows 桌面启动器重新开启 GBOS 互传。", 409)
				return
			}
			x.clip = &clipSession{images: op == "clip-images", board: board, last: board.sequence()}
		}
		s.mu.Unlock()
		http.Redirect(w, r, r.URL.Path+"?tab=share", 303)
		return
	}
	if v.Endpoint != "" && guest && op == "clip" {
		c := x.clip
		s.mu.Unlock()
		s.syncClip(w, r, x, c)
		return
	}
	s.mu.Unlock()
	if v.Endpoint == "" {
		http.Error(w, "连接已失效，请返回启动器重新开启。", 410)
		return
	}
	if guest && op == "apk" && r.Method == http.MethodGet {
		data := guestAPK
		if !verifiedTools() {
			http.Error(w, "工具包完整性检查未通过", 500)
			return
		}
		w.Header().Set("Content-Type", "application/vnd.android.package-archive")
		w.Header().Set("Content-Disposition", "attachment; filename=GBOS-Guest-Tools.apk")
		w.Write(data)
		return
	}
	if guest && op == "text" {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		if r.Method == http.MethodGet {
			io.WriteString(w, v.Inbox.Text)
			return
		}
		data, e := io.ReadAll(http.MaxBytesReader(w, r.Body, 65536))
		if e != nil || len(data) == 0 {
			http.Error(w, "invalid text", 400)
			return
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		if s.link != x || !s.validExchange() {
			http.Error(w, "expired", 410)
			return
		}
		x.sent[1] = parcel{Text: string(data), Size: fmt.Sprintf("%d B", len(data))}
		w.WriteHeader(200)
		return
	}
	if r.Method == http.MethodGet {
		if op == "get" && v.Inbox.Name != "" {
			w.Header().Set("Content-Type", "application/octet-stream")
			w.Header().Set("Content-Disposition", mime.FormatMediaType("attachment", map[string]string{"filename": v.Inbox.Name}))
			w.Header().Set("Content-Length", fmt.Sprint(len(v.Inbox.data)))
			_, _ = w.Write(v.Inbox.data)
			return
		}
		if guest && op == "" {
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			_ = page.ExecuteTemplate(w, "guest", v)
			return
		}
		http.NotFound(w, r)
		return
	}
	var item parcel
	switch op {
	case "send":
		var err error
		item, err = receive(w, r)
		if err != nil {
			http.Error(w, "发送失败。单文件上限 32 MiB，文字上限 64 KiB，请返回重试。", 400)
			return
		}
	case "clear":
	default:
		http.Error(w, "Bad action", 400)
		return
	}
	s.mu.Lock()
	if s.link != x || !s.validExchange() {
		s.mu.Unlock()
		http.Error(w, "连接已失效", 410)
		return
	}
	side := 0
	if guest {
		side = 1
	}
	x.sent[side] = item
	s.mu.Unlock()
	dest := r.URL.Path
	if !guest {
		dest += "?tab=share"
	}
	http.Redirect(w, r, dest, 303)
}
func (p parcel) PNG() bool { return len(p.data) > 8 && http.DetectContentType(p.data) == "image/png" }
