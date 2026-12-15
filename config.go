package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
)

func parseConfig(data []byte) (settings, bool) {
	var cfg settings
	ok := json.Unmarshal(data, &cfg) == nil && cfg.valid()
	return cfg, ok
}

func defaultSettings() settings { return settings{CPU: 4, RAM: 6, Screen: "auto", China: true} }

func (s *server) loadConfig() {
	path := s.configPath()
	s.configNotice = ""
	b, err := os.ReadFile(path)
	if cfg, ok := parseConfig(b); err == nil && ok {
		s.cfg = cfg
		return
	}
	s.cfg = defaultSettings()
	if os.IsNotExist(err) {
		return
	}
	s.configNotice = "配置不可用，暂用默认方案。请核对硬件和下载设置，保存前不会覆盖原配置。"
	backup, e := os.ReadFile(path + ".bak")
	if cfg, ok := parseConfig(backup); e == nil && ok {
		s.cfg = cfg
		s.configNotice = "配置读取失败，已临时载入有效备份。请核对硬件和下载设置，保存后恢复主配置。"
	}
}

func writeSettings(path string, b []byte) error {
	f, e := os.CreateTemp(filepath.Dir(path), ".settings-*")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	_, e = f.Write(b)
	if e == nil {
		e = f.Sync()
	}
	closed := f.Close()
	if e != nil {
		return e
	}
	if closed != nil {
		return closed
	}
	return os.Rename(f.Name(), path)
}

func (s *server) saveConfig(c settings) error {
	if !c.valid() {
		return fmt.Errorf("配置无效")
	}
	data, e := json.Marshal(c)
	if e != nil {
		return e
	}
	path := s.configPath()
	if e = writeSettings(path, data); e != nil {
		return e
	}
	s.configNotice = ""
	if writeSettings(path+".bak", data) != nil {
		s.configNotice = "设置已保存，但备份写入失败，请检查配置目录权限和可用空间。"
	}
	return nil
}
