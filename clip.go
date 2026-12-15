package main

import (
	"fmt"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

type textClipboard interface {
	sequence() uint32
	read() (string, uint32, error)
	write(string) (uint32, error)
}

type clipSession struct {
	// Guard these fields with server.mu, never wait for native clipboard I/O in the UI.
	seen       time.Time
	peerImages bool
	notice     string
	images     bool
	mu         sync.Mutex
	board      textClipboard
	last       uint32
}

func validClip(text string) bool {
	return len(text) > 0 && len(text) <= 65536 && utf8.ValidString(text) && !strings.ContainsRune(text, 0)
}

// A guest poll never reads the clipboard that existed at opt-in time.
func (s *server) syncClip(w http.ResponseWriter, r *http.Request, x *exchange, c *clipSession) {
	if c == nil || r.Header.Get("X-GBOS-Clip") != "1" {
		http.Error(w, "sync disabled", 403)
		return
	}
	pictures, hasImages := c.board.(pictureClipboard)
	images := hasImages && c.images && r.Header.Get("X-GBOS-Images") == "1"
	if images {
		w.Header().Set("X-GBOS-Images", "1")
	}
	incomingPNG := r.Header.Get("Content-Type") == "image/png"
	if incomingPNG && !images {
		http.Error(w, "images disabled", 403)
		return
	}
	if !c.mu.TryLock() {
		http.Error(w, "sync busy", 429)
		return
	}
	defer c.mu.Unlock()
	var pngData, dib []byte
	var incoming string
	if r.Method == http.MethodPost && incomingPNG {
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, imageLimit))
		if err != nil {
			http.Error(w, "too large", 413)
			return
		}
		img, err := decodePicture(data)
		if err != nil {
			http.Error(w, "invalid png", 400)
			return
		}
		pngData, err = encodePicture(img)
		if err != nil {
			http.Error(w, "PNG too large", 413)
			return
		}
		dib = toDIB(img)
	} else if r.Method == http.MethodPost {
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 65536))
		incoming = string(data)
		if err != nil || !validClip(incoming) {
			http.Error(w, "invalid text", 400)
			return
		}
	}

	valid := func() bool {
		s.mu.Lock()
		defer s.mu.Unlock()
		if s.link != x || x.clip != c || !s.validExchange() {
			return false
		}
		c.seen = time.Now()
		c.peerImages = images
		return true
	}
	if !valid() {
		http.Error(w, "expired", 410)
		return
	}
	if pngData != nil {
		seq, e := pictures.writePicture(pngData, dib)
		if e != nil {
			http.Error(w, "clipboard busy", 503)
			return
		}
		c.last = seq
	} else if incoming != "" {
		seq, e := c.board.write(incoming)
		if e != nil {
			http.Error(w, "clipboard busy", 503)
			return
		}
		c.last = seq
	} else if seq := c.board.sequence(); seq != 0 && seq != c.last {
		if images {
			png, observed, e := pictures.readPicture()
			if !valid() {
				http.Error(w, "expired", 410)
				return
			}
			if e == errPicture || (e == nil && len(png) > 0) {
				s.mu.Lock()
				if e == errPicture {
					c.notice = "图片超限或格式不支持，请改用文件互传"
				} else {
					c.notice = ""
				}
				s.mu.Unlock()
			}
			if e == errPicture {
				c.last = observed
				w.WriteHeader(204)
				return
			}
			if e == nil && observed != 0 && observed != c.last && len(png) > 0 {
				c.last = observed
				w.Header().Set("Content-Type", "image/png")
				w.Write(png)
				return
			}
		}
		text, observed, e := c.board.read()
		if e == nil && observed != 0 && observed != c.last {
			if !valid() {
				http.Error(w, "expired", 410)
				return
			}
			c.last = observed
			if validClip(text) {
				w.Header().Set("Content-Type", "text/plain; charset=utf-8")
				io.WriteString(w, text)
				return
			}
		}
	}
	w.WriteHeader(http.StatusNoContent)
}

var errClip = fmt.Errorf("桌面剪贴板不可用")
