package main

import (
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

const upstreamSHA = "28a4878357c62684fe716f3c8a00c7fdc4025ac9"

const qemuBuild = "20261218"
const qemuVersion = "11.2.0"
const qemuDir = "qemu-" + qemuBuild
const qemuSetupURL = "https://qemu.weilnetz.de/w64/2026/qemu-w64-setup-" + qemuBuild + ".exe"
const qemuRoute = "QEMU 官方（单路）"

type sample struct {
	Label, Result string
	Rate          float64
	Index         int
}
type routing struct {
	DirectGit, DirectRecovery bool
	GitRoute, RecoveryRoute   string
}

func measure(i int, label, url string, client *http.Client) sample {
	result := sample{Label: label, Result: "未连通或响应无效", Index: i}
	req, e := http.NewRequest("GET", url, nil)
	if e != nil {
		return result
	}
	req.Header.Set("Range", "bytes=0-524287")
	start := time.Now()
	r, e := client.Do(req)
	if e != nil {
		return result
	}
	defer r.Body.Close()
	if r.Request.URL.Scheme != "https" || !(r.StatusCode == 200 || r.StatusCode == 206 && strings.HasPrefix(r.Header.Get("Content-Range"), "bytes 0-")) {
		return result
	}
	var head [4]byte
	if _, e = io.ReadFull(r.Body, head[:]); e != nil {
		return result
	}
	if label == qemuRoute {
		if string(head[:2]) != "MZ" {
			return result
		}
	} else if string(head[:]) != "PK\x03\x04" {
		return result
	}
	if _, e = io.CopyN(io.Discard, r.Body, 524288-4); e != nil {
		return result
	}
	elapsed := time.Since(start)
	result.Rate = .5 / elapsed.Seconds()
	result.Result = fmt.Sprintf("%.2f MiB/s · %d ms", result.Rate, elapsed.Milliseconds())
	return result
}
func prefer(rows []sample) routing {
	r := routing{DirectGit: len(rows) > 1 && rows[0].Rate > rows[1].Rate, DirectRecovery: len(rows) > 3 && rows[3].Label == "自定义恢复镜像" && rows[2].Rate > rows[3].Rate}
	var git, rec float64
	for _, row := range rows {
		if strings.HasPrefix(row.Label, "GitHub ") && row.Rate > git {
			git = row.Rate
			r.GitRoute = row.Label
			r.DirectGit = row.Label == "GitHub 直连"
		}
		if strings.Contains(row.Label, "恢复") && row.Rate > rec {
			rec = row.Rate
			r.RecoveryRoute = row.Label
			r.DirectRecovery = row.Label != "自定义恢复镜像"
		}
	}
	return r
}
func (s *server) testRoutes() {
	urls := []string{"https://codeload.github.com/ArtemPozharov/gbos-win-whpx/zip/" + upstreamSHA, "https://gh-proxy.org/https://github.com/ArtemPozharov/gbos-win-whpx/archive/" + upstreamSHA + ".zip", "https://dl.google.com/device/recovery/ruby-user/16452207/recovery.zip"}
	labels := []string{"GitHub 直连", "GitHub gh-proxy.org", "Google 官方恢复包", "自定义恢复镜像"}
	if s.cfg.Mirror != "" {
		urls = append(urls, s.cfg.Mirror)
	}
	labels = append(labels[:len(urls)], qemuRoute)
	urls = append(urls, qemuSetupURL)
	for _, proxy := range []string{"gh-proxy.com"} {
		labels = append(labels, "GitHub "+proxy)
		urls = append(urls, "https://"+proxy+"/https://github.com/ArtemPozharov/gbos-win-whpx/archive/"+upstreamSHA+".zip")
	}
	labels = append(labels, "Google 恢复包 · CDN", "Google 恢复包 · 备用")
	urls = append(urls, strings.Replace(urls[2], "dl.google.com", "redirector.gvt1.com/edgedl", 1), strings.Replace(urls[2], "dl.google.com", "dl-ssl.google.com", 1))
	s.busy = true
	s.testing = true
	s.status = "正在检测下载线路。"
	s.samples = nil
	go func() {
		results := make(chan sample, len(urls))
		client := &http.Client{Timeout: 12 * time.Second}
		for i, u := range urls {
			go func() { results <- measure(i, labels[i], u, client) }()
		}
		rows := make([]sample, len(urls))
		for range urls {
			v := <-results
			rows[v.Index] = v
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		s.samples = rows
		s.routes = prefer(rows)
		s.busy = false
		s.testing = false
		s.status = "线路检测结束，请查看下方结果。"
		s.record(s.status)
	}()
}
