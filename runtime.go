package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"fmt"
	"io"

	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const pythonVersion = "3.13.12"
const pythonHash = "76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0"

func portable(home string) string {
	return filepath.Join(filepath.Dir(home), "Python-"+pythonVersion, "python.exe")
}
func usablePython(path string) bool {
	if !filepath.IsAbs(path) || strings.Contains(strings.ToLower(path), "\\windowsapps\\") {
		return false
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	c := exec.CommandContext(ctx, path, "-I", "-c", "import sys;sys.exit(sys.version_info < (3,11))")
	hide(c)
	return c.Run() == nil
}
func pythonFor(home string, log io.Writer, china bool) (string, error) {
	path, _ := exec.LookPath("python.exe")
	if usablePython(path) {
		return path, nil
	}
	dest := portable(home)
	if usablePython(dest) {
		return dest, nil
	}
	pathPart := pythonVersion + "/python-" + pythonVersion + "-embed-amd64.zip"
	hosts := []string{"https://www.python.org/ftp/python/"}
	if china {
		hosts = append([]string{"https://mirrors.huaweicloud.com/python/", "https://mirrors.aliyun.com/python-release/windows/"}, hosts...)
	}
	var last error
	for _, base := range hosts {
		fmt.Fprintln(log, "正在安装便携 Python", pythonVersion, base)
		data, err := getBytes(base+pathPart, 32<<20, 90*time.Second)
		if err != nil {
			last = err
			continue
		}
		last = unpackPython(data, filepath.Dir(dest), pythonHash)
		if last == nil {
			break
		}
	}
	if last != nil {
		return "", last
	}
	if !usablePython(dest) {
		return "", fmt.Errorf("便携 Python 启动失败，请检查 Windows 运行库")
	}
	return dest, nil
}
func unpackPython(data []byte, dest, hash string) error {
	if fmt.Sprintf("%x", sha256.Sum256(data)) != hash {
		return fmt.Errorf("Python SHA-256 不匹配")
	}
	z, e := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if e != nil {
		return e
	}
	tmp, e := os.MkdirTemp(filepath.Dir(dest), "py-stage-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(tmp)
	for _, f := range z.File {
		if !filepath.IsLocal(f.Name) || filepath.Base(f.Name) != f.Name {
			return fmt.Errorf("无效运行库路径")
		}
		r, e := f.Open()
		if e != nil {
			return e
		}
		b, e := io.ReadAll(r)
		r.Close()
		if e != nil {
			return e
		}
		if e = os.WriteFile(filepath.Join(tmp, f.Name), b, 0700); e != nil {
			return e
		}
	}
	if !filesExist(tmp, "python.exe", "python313.dll") {
		return fmt.Errorf("运行库不完整")
	}
	return os.Rename(tmp, dest)
}
