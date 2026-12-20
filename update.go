package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"debug/pe"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const currentVersion = "v0.29.0"
const project = "U0Axuan/gbos-launcher"

type asset struct {
	Name, Digest string
	URL          string `json:"browser_download_url"`
}
type release struct {
	Tag    string `json:"tag_name"`
	Draft  bool
	Assets []asset
}
type candidate struct {
	Tag  string
	File asset
}

var semver = regexp.MustCompile(`^v(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})$`)

func newer(a, b string) bool {
	x, y := semver.FindStringSubmatch(a), semver.FindStringSubmatch(b)
	if x == nil || y == nil {
		return false
	}
	for i := 1; i <= 3; i++ {
		l, _ := strconv.Atoi(x[i])
		r, _ := strconv.Atoi(y[i])
		if l != r {
			return l > r
		}
	}
	return false
}
func selectRelease(list []release) (candidate, error) {
	var best candidate
	for _, r := range list {
		if r.Draft || !newer(r.Tag, currentVersion) || (best.Tag != "" && !newer(r.Tag, best.Tag)) {
			continue
		}
		name := "GBOS-Launcher-" + r.Tag + "-windows-x64.zip"
		for _, a := range r.Assets {
			if a.Name != name || a.URL != "https://github.com/"+project+"/releases/download/"+r.Tag+"/"+name {
				continue
			}
			best = candidate{r.Tag, a}
		}
	}
	if best.Tag != "" {
		d, err := hex.DecodeString(strings.TrimPrefix(best.File.Digest, "sha256:"))
		if err != nil || !strings.HasPrefix(best.File.Digest, "sha256:") || len(d) != 32 {
			return candidate{}, fmt.Errorf("新版缺少有效的 GitHub SHA-256，请到发布页核对")
		}
	}
	return best, nil
}
func getBytes(url string, limit int64, timeout time.Duration) ([]byte, error) {
	client := http.Client{Timeout: timeout}
	r, e := client.Get(url)
	if e != nil {
		return nil, fmt.Errorf("无法连接下载服务")
	}
	defer r.Body.Close()
	if r.StatusCode != 200 || r.Request.URL.Scheme != "https" {
		return nil, fmt.Errorf("下载服务返回 HTTP %d", r.StatusCode)
	}
	b, e := io.ReadAll(io.LimitReader(r.Body, limit+1))
	if e != nil || int64(len(b)) > limit {
		return nil, fmt.Errorf("响应过大或下载中断")
	}
	return b, nil
}
func latest() (candidate, error) {
	b, e := getBytes("https://api.github.com/repos/"+project+"/releases?per_page=30", 4<<20, 15*time.Second)
	if e != nil {
		return candidate{}, e
	}
	var releases []release
	if json.Unmarshal(b, &releases) != nil {
		return candidate{}, fmt.Errorf("无法解析发布列表")
	}
	return selectRelease(releases)
}
func unpackUpdate(b []byte, checksum string) ([]byte, error) {
	if fmt.Sprintf("sha256:%x", sha256.Sum256(b)) != checksum {
		return nil, fmt.Errorf("更新包校验失败，已停止")
	}
	z, e := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	if e != nil {
		return nil, e
	}
	for _, f := range z.File {
		if f.Name != "GBOS-Launcher.exe" || f.UncompressedSize64 > 96<<20 {
			continue
		}
		reader, e := f.Open()
		if e != nil {
			return nil, e
		}
		defer reader.Close()
		data, e := io.ReadAll(io.LimitReader(reader, 96<<20+1))
		if e != nil || len(data) > 96<<20 {
			return nil, fmt.Errorf("读取新版程序失败")
		}
		exe, e := pe.NewFile(bytes.NewReader(data))
		if e != nil || exe.Machine != pe.IMAGE_FILE_MACHINE_AMD64 || exe.Characteristics&pe.IMAGE_FILE_DLL != 0 {
			return nil, fmt.Errorf("不是 Windows x64 启动器")
		}
		return data, nil
	}
	return nil, fmt.Errorf("更新包中没有启动器")
}
func replaceLauncher(path string, data []byte, check func(string) error) error {
	f, e := os.CreateTemp(filepath.Dir(path), "GBOS-stage-*.exe")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	_, e = f.Write(data)
	if e == nil {
		e = f.Sync()
	}
	closeErr := f.Close()
	if e != nil {
		return e
	}
	if closeErr != nil {
		return closeErr
	}
	backup := path + "." + currentVersion + ".bak"
	if _, e = os.Stat(backup); !os.IsNotExist(e) {
		return fmt.Errorf("同版本备份已经存在，请先检查 %s", backup)
	}
	if e = check(f.Name()); e != nil {
		return fmt.Errorf("新版预检未通过，当前版本未变：%w", e)
	}
	if e = os.Rename(path, backup); e != nil {
		return e
	}
	if e = os.Rename(f.Name(), path); e != nil {
		if re := os.Rename(backup, path); re != nil {
			return fmt.Errorf("还原失败，请将 %s 改回原名", backup)
		}
		return e
	}
	if e = check(path); e != nil {
		// Quarantine the failed image before restoring the known-good program.
		if moveErr := os.Rename(path, f.Name()); moveErr != nil {
			return fmt.Errorf("新版自检失败，无法移走新版，旧版保留在 %s：%w", backup, moveErr)
		}
		if re := os.Rename(backup, path); re != nil {
			return fmt.Errorf("未能恢复原路径，请将 %s 改回原名：%w", backup, re)
		}
		return fmt.Errorf("新版安装后自检失败，已恢复原版本：%w", e)
	}
	return nil
}
func upgrade(c candidate, china, direct bool) error {
	urls := []string{c.File.URL}
	if china {
		urls = append([]string{"https://gh-proxy.org/" + c.File.URL, "https://gh-proxy.com/" + c.File.URL}, urls...)
		if direct {
			urls[0], urls[2] = urls[2], urls[0]
		}
	}
	var e error
	for _, url := range urls {
		var b, data []byte
		b, e = getBytes(url, 64<<20, 90*time.Second)
		if e != nil {
			continue
		}
		data, e = unpackUpdate(b, c.File.Digest)
		if e != nil {
			continue
		}
		path, err := os.Executable()
		if err != nil {
			return err
		}
		return replaceLauncher(path, data, func(staged string) error { return probeLauncher(staged, c.Tag) })
	}
	return e
}
func (s *server) checkRelease() {
	if s.checking || s.updated {
		return
	}
	s.checking = true
	s.updateNote = "正在查询 GitHub 发布版本…"
	go func() {
		c, e := latest()
		s.mu.Lock()
		defer s.mu.Unlock()
		s.checking = false
		s.next = c
		switch {
		case e != nil:
			s.updateNote = e.Error()
		case c.Tag != "":
			s.updateNote = "可更新到 " + c.Tag
		default:
			s.updateNote = "没有找到更高版本的 Windows x64 发布包。"
		}
	}()
}
func (s *server) applyRelease(tag string) {
	if s.checking || s.updated || tag == "" || tag != s.next.Tag {
		return
	}
	s.busy = true
	s.updateNote = "正在下载并验证 " + tag
	c, cn, direct := s.next, s.cfg.China, s.routes.DirectGit
	go func() {
		err := upgrade(c, cn, direct)
		s.mu.Lock()
		defer s.mu.Unlock()
		s.busy = false
		if err != nil {
			s.updateNote = "更新未完成：" + err.Error()
			return
		}
		s.updated = true
		s.next = candidate{}
		s.updateNote = tag + " 已安装。重新打开启动器后同步 Guest Tools，原程序已备份。"
	}()
}
func (view) AppVersion() string { return currentVersion }

// The preceding launcher only replaces the EXE. Refresh its companion on the
// first normal run, never during a staged self-test or rollback.
func syncCompanion(dir string) error {
	if !verifiedTools() {
		return fmt.Errorf("内置 Guest Tools 校验失败")
	}
	target := filepath.Join(dir, "GBOS-Guest-Tools.apk")
	if info, err := os.Lstat(target); err == nil {
		if !info.Mode().IsRegular() || info.Size() > 32<<20 {
			return fmt.Errorf("工具包路径异常，已保留原文件")
		}
		old, err := os.ReadFile(target)
		if err != nil {
			return err
		}
		if bytes.Equal(old, guestAPK) {
			return nil
		}
		backup := fmt.Sprintf("%s.%x.bak", target, sha256.Sum256(old))
		if b, e := os.ReadFile(backup); os.IsNotExist(e) {
			if e = writeSettings(backup, old); e != nil {
				return e
			}
		} else if e != nil || !bytes.Equal(b, old) {
			return fmt.Errorf("无法核对旧工具包备份")
		}
	} else if !os.IsNotExist(err) {
		return err
	}
	return writeSettings(target, guestAPK)
}
