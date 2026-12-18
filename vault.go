package main

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

//go:embed vault.py
var vaultSource string

type point struct {
	ID, Name, Created, Volume, SHA256, Kind string
	Size                                    int64
	Schema                                  int
}

var pointID = regexp.MustCompile(`^[0-9]{8}-[0-9]{6}-[0-9a-f]{8}$`)

func points(home string, bin, virgl bool, fyde ...bool) ([]point, string) {
	dir := filepath.Join(home, "snapshots")
	if virgl {
		dir = filepath.Join(home, "snapshots-virgl")
	}
	if len(fyde) > 0 && fyde[0] {
		dir = filepath.Join(home, "fyde-snapshots")
	}
	entries, err := os.ReadDir(dir)
	if err != nil && !os.IsNotExist(err) {
		return nil, "无法读取快照目录。"
	}
	var rows []point
	var total int64
	for i := len(entries) - 1; i >= 0; i-- {
		e := entries[i]
		id := strings.TrimPrefix(e.Name(), "bin-")
		if (id != e.Name()) != bin || !e.IsDir() || !pointID.MatchString(id) {
			continue
		}
		folder := filepath.Join(dir, e.Name())
		manifest := filepath.Join(folder, "point.json")
		m, err := os.Lstat(manifest)
		if err != nil || !m.Mode().IsRegular() || m.Size() > 8192 {
			continue
		}
		b, err := os.ReadFile(manifest)
		var p point
		if err != nil || json.Unmarshal(b, &p) != nil || p.Schema != 1 || p.Kind != "delta" || len(p.SHA256) != 64 {
			continue
		}
		p.ID = id
		f, err := os.Lstat(filepath.Join(folder, "disk.qcow2"))
		if err != nil || !f.Mode().IsRegular() || f.Size() != p.Size {
			p.Volume = "文件异常"
		} else {
			p.Volume = fmt.Sprintf("%.1f MiB", float64(p.Size)/1048576)
			total += p.Size
		}
		rows = append(rows, p)
	}
	return rows, fmt.Sprintf("共 %d 个 · %.1f MiB", len(rows), float64(total)/1048576)
}

var vaultStatus = map[string]string{"recycle": "已移入回收站，可随时还原。", "undelete": "已移回快照列表，用户盘未变更。", "purge": "已永久删除该快照。", "snapshot": "快照已创建并校验。", "verify": "恢复点校验通过。", "restore": "用户盘已恢复，可从快照列表撤销。", "backup": "独立备份已完成，具体目录见任务日志。", "import-backup": "已从独立备份恢复。"}

func (s *server) vaultRequest(action, base, key, confirm string) bool {
	marker := "prepared/.unclean"
	if !s.cfg.SoftwareGPU {
		marker += "-virgl"
	}
	if s.machine().Image != "" {
		if !filesExist(s.home, "fyde-system.qcow2") || filesExist(s.home, ".fyde-unclean") {
			s.status = "请先安装 FydeOS 并正常关机。"
			return false
		}
	} else if !prepared(s.home) || filesExist(s.home, marker) || (!s.cfg.SoftwareGPU && !filesExist(s.home, "prepared/base-virgl.qcow2")) {
		s.status = "请先完成当前模式的安装和磁盘检查，并正常关机。"
		return false
	}
	if (action == "restore" || action == "import-backup") && confirm != "yes" {
		s.status = "请确认要恢复用户盘。"
		return false
	}
	if action == "purge" && confirm != "yes" {
		s.status = "请确认永久删除该快照。"
		return false
	}
	if (action == "purge" || action == "recycle" || action == "undelete" || action == "restore" || action == "verify") && !pointID.MatchString(key) {
		s.status = "恢复点编号无效。"
		return false
	}
	if (action == "backup" || action == "import-backup") && (!filepath.IsAbs(base) || strings.HasPrefix(base, `\\`)) {
		s.status = "请指定本机绝对路径。"
		return false
	}
	return true
}
