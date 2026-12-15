package main

import (
	"fmt"
	"io"
	"net/http"
	"strings"
	"sync"
	"unicode/utf8"
)

type textClipboard interface {
	sequence() uint32
	read() (string, uint32, error)
	write(string) (uint32, error)
}

type clipSession struct {
	mu    sync.Mutex
	board textClipboard
	last  uint32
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
	var incoming string
	if r.Method == http.MethodPost {
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 65536))
		incoming = string(data)
		if err != nil || !validClip(incoming) {
			http.Error(w, "invalid text", 400)
			return
		}
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	valid := func() bool {
		s.mu.Lock()
		defer s.mu.Unlock()
		return s.link == x && x.clip == c && s.validExchange()
	}
	if !valid() {
		http.Error(w, "expired", 410)
		return
	}
	if incoming != "" {
		seq, e := c.board.write(incoming)
		if e != nil {
			http.Error(w, "clipboard busy", 503)
			return
		}
		c.last = seq
	} else if seq := c.board.sequence(); seq != 0 && seq != c.last {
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
