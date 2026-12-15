package main

import (
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"unicode/utf8"
)

type instance struct{ ID, Name, Image string }
type catalog struct {
	Active string
	List   []instance
}

var validID = regexp.MustCompile("^[0-9a-f]{48}$")

func officialImage(v string) bool { return v == "official:iris" || v == "official:apu" }

func (s *server) profileFile(name string) string {
	root := filepath.Dir(s.logDir)
	if s.catalog.Active != "" {
		root = filepath.Join(root, "instances", s.catalog.Active)
	}
	return filepath.Join(root, name)
}
func (s *server) registry() string { return filepath.Join(filepath.Dir(s.logDir), "machines.json") }
func (s *server) machine() instance {
	for _, m := range s.catalog.List {
		if m.ID == s.catalog.Active {
			return m
		}
	}
	return instance{Name: "Googlebook OS"}
}
func (s *server) loadMachines() {
	s.primary = s.original
	var data catalog
	b, e := os.ReadFile(s.registry())
	if e != nil || json.Unmarshal(b, &data) != nil {
		return
	}
	for _, m := range data.List {
		if !validID.MatchString(m.ID) {
			return
		}
	}
	s.catalog = data
	if s.machine().ID != data.Active {
		s.catalog.Active = ""
	}
	s.selectMachine()
}
func (s *server) selectMachine() {
	s.home = s.primary
	if s.catalog.Active != "" {
		s.home = filepath.Join(filepath.Dir(s.primary), "instances", s.catalog.Active, "VM")
	}
	s.restoreLocation()
	s.loadConfig()
	s.folderDraft, s.folderNote, s.logfile, s.installFault, s.pending, s.report = "", "", "", "", "", ""
	s.events = nil
	s.samples = nil
	s.routes = routing{}
	s.link = nil
	s.unmount()
}
func (s *server) manageMachine(r *http.Request) {
	if s.busy || s.testing || s.probing {
		s.status = "请在当前任务结束后切换实例。"
		return
	}
	c := s.catalog
	c.List = append([]instance(nil), c.List...)
	f := r.PostForm.Get
	name := strings.TrimSpace(f("name"))
	switch f("act") {
	case "machine-new", "machine-image":
		edit := f("act") == "machine-image"
		if !edit {
			if name == "" || utf8.RuneCountInString(name) > 48 {
				s.status = "请输入 1–48 字的名称。"
				return
			}
			for _, m := range append(c.List, instance{Name: "Googlebook OS"}) {
				if strings.EqualFold(name, m.Name) {
					s.status = "实例名称重复。"
					return
				}
			}
		}
		image := strings.Trim(strings.TrimSpace(f("image")), "\"")
		switch source := f("source"); source {
		case "gbos":
			image = ""
		case "local":
			if image == "" || officialImage(image) {
				s.status = "请选择 FydeOS 本地镜像"
				return
			}
		case "official:iris", "official:apu":
			image = source
		case "":
		default:
			s.status = "未知镜像来源"
			return
		}
		if image != "" && !officialImage(image) {
			ext := strings.ToLower(filepath.Ext(image))
			info, err := os.Stat(image)
			if !localPath(image) || (ext != ".bin" && ext != ".img") || err != nil || !info.Mode().IsRegular() {
				s.status = "请选择本地 FydeOS .bin 或 .img 文件。"
				return
			}
		}
		if edit {
			if image == "" || s.machine().Image == "" || f("instance") != c.Active {
				s.status = "实例已变化，请重新选择"
				return
			}
			for i := range c.List {
				if c.List[i].ID == c.Active {
					c.List[i].Image = image
				}
			}
			break
		}
		var size int
		if image == "" && f("newsize") != "" {
			size, _ = strconv.Atoi(f("newsize"))
			if !allowedDataSize(size) {
				s.status = "请选择支持的初始容量"
				return
			}
		}
		id, e := newToken()
		if e != nil || os.MkdirAll(filepath.Join(filepath.Dir(s.logDir), "instances", id), 0700) != nil {
			s.status = "无法创建实例目录。"
			return
		}
		if size != 0 {
			initial := defaultSettings()
			initial.DataGiB = size
			b, _ := json.Marshal(initial)
			if writeSettings(filepath.Join(filepath.Dir(s.logDir), "instances", id, "settings.json"), b) != nil {
				s.status = "无法保存初始容量，未切换虚拟机"
				return
			}
		}
		c.Active = id
		c.List = append(c.List, instance{id, name, image})
	case "machine-switch":
		id := f("id")
		ok := id == ""
		for _, m := range c.List {
			if m.ID == id {
				ok = true
			}
		}
		if !ok {
			s.status = "实例已不存在。"
			return
		}
		c.Active = id
	default:
		return
	}
	data, _ := json.Marshal(c)
	if writeSettings(s.registry(), data) != nil {
		s.status = "未能保存实例列表。"
		return
	}
	s.catalog = c
	s.selectMachine()
	s.status = "当前实例 · " + s.machine().Name
}
func (s *server) conflicts(home string) bool {
	if s.primary == "" {
		return false
	}
	for _, m := range append(append([]instance{}, s.catalog.List...), instance{}) {
		if m.ID == s.catalog.Active {
			continue
		}
		p := s.instancePath(m)
		if overlaps(home, p) || overlaps(p, home) {
			return true
		}
	}
	return false
}

func (s *server) instancePath(m instance) string {
	p := s.primary
	base := filepath.Dir(s.logDir)
	if m.ID != "" {
		p = filepath.Join(filepath.Dir(s.primary), "instances", m.ID, "VM")
		base = filepath.Join(base, "instances", m.ID)
	}
	b, _ := os.ReadFile(filepath.Join(base, "location.json"))
	var custom string
	if json.Unmarshal(b, &custom) == nil && localPath(custom) {
		p = custom
	}
	return p
}

func (s *server) recoverySource() string {
	if s.primary == "" || s.machine().Image != "" || filesExist(s.home, "prepared/base.qcow2") {
		return ""
	}
	for _, m := range append([]instance{{}}, s.catalog.List...) {
		if m.ID == s.catalog.Active || m.Image != "" {
			continue
		}
		p := filepath.Join(s.instancePath(m), "downloads", "ruby-recovery.zip")
		if info, e := os.Lstat(p); e == nil && info.Mode().IsRegular() && info.Size() > 0 {
			return p
		}
	}
	return ""
}
