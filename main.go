package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/subtle"
	"embed"
	"encoding/hex"
	"fmt"
	"html/template"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

//go:embed workbench.js
var workbench []byte

//go:embed page.html
var assets embed.FS
var page = template.Must(template.ParseFS(assets, "page.html"))

const title = "GBOS Launcher 0.33.3"

var upstreamFiles = []string{"install.ps1", "Start-Googlebook.bat", "launcher/launch_googlebook.py"}

func filesExist(dir string, files ...string) bool {
	if dir == "" || !filepath.IsAbs(dir) {
		return false
	}
	for _, f := range files {
		info, err := os.Stat(filepath.Join(dir, filepath.FromSlash(f)))
		if err != nil || !info.Mode().IsRegular() {
			return false
		}
	}
	return true
}
func prepared(dir string) bool {
	return filesExist(dir, "prepared/base.qcow2", "prepared/vm.json")
}

type server struct {
	bridge                                              *hostBridge
	goodPID                                             int
	safeRun                                             bool
	sharedPID                                           int
	catalog                                             catalog
	primary                                             string
	additional                                          []*folderShare
	activeFyde                                          bool
	hostCtx                                             context.Context
	probing                                             bool
	desktopDone                                         chan struct{}
	activeScreen                                        string
	configNotice                                        string
	installFault                                        string
	events                                              []event
	mount                                               *folderShare
	folderDraft, folderNote                             string
	link                                                *exchange
	checking, updated, testing                          bool
	next                                                candidate
	updateNote                                          string
	routes                                              routing
	samples                                             []sample
	report                                              string
	pending                                             string
	original                                            string
	home                                                string
	cfg                                                 settings
	mu                                                  sync.Mutex
	token, host, dir, logDir, hostInfo, status, logfile string
	busy                                                bool
	exit                                                func()
	command                                             func(string, string) (*exec.Cmd, error)
}
type view struct {
	RecentRuns                              []runStats
	LastSleepProbe                          string
	SharedRecovery                          bool
	DiskTotal, DiskFile, DataCreated        string
	HasBase                                 bool
	MemoryWarning                           string
	Machine                                 instance
	Machines                                []instance
	MoreShares                              []*shareView
	FydeDisk, FydeDirty, Fyde, Safe         bool
	Probing                                 bool
	Display                                 string
	WindowResolution, FullResolution        string
	ConfigNotice                            string
	Plan                                    bool
	Archived                                string
	Help                                    remedy
	State                                   string
	Blocked, Sharing                        bool
	Events                                  []event
	Mount                                   *shareView
	Favorites                               []favorite
	Saved                                   bool
	FolderDraft, FolderNote                 string
	Bridge, Paired                          bool
	PairCode                                string
	Exchange                                exchangeView
	Points, Trashed                         []point
	BinSummary                              string
	PointSummary                            string
	Sleeping, VirGL, UserDisk               bool
	Unclean                                 bool
	Hypervisor                              string
	Checking, Updated, Testing              bool
	Next, UpdateNote                        string
	Routes                                  routing
	Samples                                 []sample
	Report, Pending                         string
	Space, Warning, Qemu                    string
	Tab, Cache                              string
	Task                                    transfer
	Config                                  settings
	Home, Version                           string
	Installed                               bool
	Path, Folder, Info, Status, Log, LogDir string
	Valid, Ready, Busy                      bool
}

func tail(path string) string {
	f, err := os.Open(path)
	if err != nil {
		return ""
	}
	defer f.Close()
	const limit = 48000
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return ""
	}
	size := min(info.Size(), int64(limit))
	buf := make([]byte, size)
	n, _ := f.ReadAt(buf, info.Size()-size)
	// Windows PowerShell and upstream tools may use different encodings.
	return strings.ToValidUTF8(string(buf[:n]), "�")
}
func (s *server) serve(w http.ResponseWriter, r *http.Request) {
	if r.Host == s.guestHost() {
		s.exchangeHTTP(w, r, true)
		return
	}
	if r.Host != s.host || subtle.ConstantTimeCompare([]byte(r.URL.Path), []byte("/"+s.token)) != 1 {
		http.NotFound(w, r)
		return
	}
	if r.URL.Query().Has("exchange") {
		s.exchangeHTTP(w, r, false)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Referrer-Policy", "same-origin")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Content-Security-Policy", "default-src 'none'; img-src 'self' data:; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
	if r.Method == http.MethodGet && r.URL.Query().Get("ui") == "performance.csv" {
		s.mu.Lock()
		runs := s.recentRuns()
		s.mu.Unlock()
		w.Header().Set("Content-Type", "text/csv; charset=utf-8")
		w.Header().Set("Content-Disposition", `attachment; filename="GBOS-performance.csv"`)
		writeRunCSV(w, runs)
		return
	}
	if r.Method == http.MethodGet && r.URL.Query().Get("ui") == "frame" {
		s.frame(w, r)
		return
	}
	if r.Method == http.MethodGet && r.URL.Query().Get("ui") == "window-state" {
		s.mu.Lock()
		busy := s.busy
		s.mu.Unlock()
		if busy {
			w.WriteHeader(http.StatusConflict)
		} else {
			w.WriteHeader(http.StatusNoContent)
		}
		return
	}
	if r.Method == http.MethodGet && r.URL.Query().Get("ui") == "workbench" {
		w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
		w.Write(workbench)
		return
	}
	if r.Method == http.MethodPost {
		if o := r.Header.Get("Origin"); o != "" && o != "http://"+s.host {
			http.Error(w, "Forbidden", 403)
			return
		}
		if r.URL.Query().Get("ui") == "usb-inventory" {
			if r.Header.Get("Origin") != "http://"+s.host {
				http.Error(w, "来源错误", 403)
				return
			}
			data, err := usbInventory()
			if err != nil {
				http.Error(w, "无法读取 USB 设备，请手动填写编号", 503)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			w.Write(data)
			return
		}
		if r.URL.Query().Get("ui") == "direct" {
			s.directTransfer(w, r)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 12000)
		if err := r.ParseForm(); err != nil {
			http.Error(w, "Bad form", 400)
			return
		}
		if r.PostForm.Get("act") == "pick-image" {
			_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})
			name, err := pickImage()
			if err != nil {
				http.Error(w, "请直接输入镜像路径", 500)
				return
			}
			w.Header().Set("Content-Type", "text/plain; charset=utf-8")
			io.WriteString(w, name)
			return
		}
		s.mu.Lock()
		act := r.PostForm.Get("act")
		if strings.HasPrefix(act, "folder-") {
			s.folderNote = ""
			switch act {
			case "folder-pair":
				s.beginPair()
			case "folder-unpair":
				if e := os.Remove(s.pairFile()); e != nil && !os.IsNotExist(e) {
					s.folderNote = "无法删除配对记录，请检查权限。"
					break
				}
				s.stopBridge()
				s.startBridge()
				s.folderNote = "已撤销配对。原 Guest Tools 不能再访问，WebDAV 独立管理。"
			case "folder-reveal":
				if m := s.mount; m != nil && m.snapshot().Session == r.PostForm.Get("session") {
					if st, e := os.Lstat(m.Folder); e != nil || !st.IsDir() || openUI(m.Folder) != nil {
						s.folderNote = "无法打开电脑目录。"
					}
				}
			case "folder-remember-auto":
				m := s.mount
				if m == nil || m.snapshot().Session != r.PostForm.Get("session") || s.activeFyde {
					s.folderNote = "共享已变化，请重新确认。"
					break
				}
				s.folderNote = s.saveFavorite(favorite{m.Folder, m.listener.Addr().(*net.TCPAddr).Port}, false)
				if s.folderNote != "" {
					break
				}
				if s.cfg.AutoShare {
					s.folderNote = "已收藏，开机时将自动只读共享。"
					break
				}
				r.PostForm.Set("enabled", "yes")
				fallthrough
			case "folder-auto":
				c := s.cfg
				c.AutoShare = r.PostForm.Get("enabled") == "yes"
				if err := s.saveConfig(c); err != nil {
					s.folderNote = "保存失败，请检查配置目录。"
					break
				}
				s.cfg = c
				s.sharedPID = s.progress().PID
				s.folderNote = "已保存，下次启动生效。"
			case "folder-quick", "folder-public":
				task := s.progress()
				if !task.VM || task.PID <= 0 || s.cfg.Offline {
					s.folderNote = "请先启动联网的虚拟机。"
					break
				}
				home, logfile := s.home, s.logfile
				var chosen string
				var err error
				if act == "folder-quick" {
					s.mu.Unlock()
					_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})
					chosen, err = pickFolder()
					s.mu.Lock()
				} else {
					var user string
					user, err = os.UserHomeDir()
					if err == nil {
						chosen = filepath.Join(user, "GBOS Shared")
						err = os.Mkdir(chosen, 0700)
						if os.IsExist(err) {
							err = nil
						}
					}
				}
				if err != nil {
					s.folderNote = "无法选择或创建目录，请使用下方手动设置。"
					break
				}
				if chosen == "" {
					break
				}
				if home != s.home || logfile != s.logfile || task.PID != s.progress().PID {
					s.folderNote = "虚拟机已切换，请重新选择。"
					break
				}
				s.folderNote = s.mountFolder(chosen, false)
				if s.folderNote == "" {
					s.record("已只读共享电脑文件夹")
					if s.bridge != nil && s.bridge.key == "" {
						s.beginPair()
					}
				}
			case "folder-pick":
				s.mu.Unlock()
				_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})
				chosen, err := pickFolder()
				s.mu.Lock()
				if err != nil {
					s.folderNote = "无法打开目录选择器，请直接输入路径。"
				} else if chosen != "" {
					s.folderDraft = chosen
				}
			case "folder-forget":
				path := r.PostForm.Get("folder")
				if s.favorite(path).Path != "" {
					s.folderNote = s.saveFavorite(favorite{Path: path}, true)
					if s.folderNote == "" {
						if strings.EqualFold(s.folderDraft, path) {
							s.folderDraft = ""
						}
						s.folderNote = "已移除常用目录，电脑上的文件保持原样。"
					}
				}
			case "folder-rotate":
				if s.mount != nil && s.mount.snapshot().Session == r.PostForm.Get("session") {
					if s.mount.rotate() {
						s.record("已重置共享密码")
						s.folderNote = "旧密码已失效。地址不变，请在虚拟机中更新密码。"
					} else {
						s.folderNote = "有请求正在处理，请稍后再重置密码。"
					}
				}
			case "folder-star":
				if m := s.mount; m != nil && m.snapshot().Session == r.PostForm.Get("session") {
					s.folderNote = s.saveFavorite(favorite{m.Folder, m.listener.Addr().(*net.TCPAddr).Port}, false)
				}
			case "folder-open", "folder-reopen":
				path := r.PostForm.Get("folder")
				if act == "folder-reopen" && s.favorite(path).Path == "" {
					s.folderNote = "常用目录已变更，请重新选择。"
					break
				}
				s.folderDraft = path
				s.folderNote = s.mountFolder(path, act == "folder-open" && r.PostForm.Get("write") == "yes")
				if s.folderNote == "" {
					s.record("已开启电脑目录共享")
					m := s.mount
					prev := s.favorite(m.Folder)
					port := m.listener.Addr().(*net.TCPAddr).Port
					if prev.Path != "" || r.PostForm.Get("remember") == "yes" {
						s.folderNote = s.saveFavorite(favorite{m.Folder, port}, false)
						if s.folderNote == "" && prev.Port != 0 && prev.Port != port {
							s.folderNote = "原端口不可用，已改用新地址。请更新虚拟机中的地址和密码。"
						}
					}
				}
			case "folder-stop":
				for idx, item := range s.additional {
					if item.snapshot().Session == r.PostForm.Get("session") {
						item.stop()
						s.additional = append(s.additional[:idx], s.additional[idx+1:]...)
						break
					}
				}
			case "folder-close":
				if session := r.PostForm.Get("session"); session != "" && s.mount != nil && session != s.mount.snapshot().Session {
					s.folderNote = "共享会话已变更，请确认当前目录后再停止。"
					break
				}
				if s.mount != nil {
					s.record("已停止电脑目录共享")
				}
				if len(s.additional) > 0 {
					s.mount.stop()
					i := len(s.additional) - 1
					s.mount = s.additional[i]
					s.additional = s.additional[:i]
				} else {
					s.unmount()
				}
				s.folderNote = "已停止共享，原地址与密码已失效。"
			}
			s.mu.Unlock()
			http.Redirect(w, r, "/"+s.token+"?tab=folders", 303)
			return
		}
		if s.busy && (act == "adb-repair" || act == "shutdown" || act == "restart" || act == "hibernate" || act == "freeze" || act == "thaw" || act == "preview" || act == "hide-preview") && r.PostForm.Get("power") == "yes" {
			s.power(act, r.PostForm.Get("pid"))
		}
		if s.busy && (act == "pause" || act == "resume" || act == "cancel") {
			s.control(act)
		}
		if s.probing && (act == "launch" || act == "install" || act == "virgl" || act == "fyde" || act == "gpucheck" || act == "prepare" || act == "start") {
			s.status = "正在检查本机环境，请稍后重试。"
		} else if !s.busy {
			switch r.PostForm.Get("act") {
			case "clone-bt", "clone-pastel", "clone-vulkan", "safe-launch", "compact", "grow", "expand", "repair", "rollback", "recycle", "purge", "undelete", "snapshot", "backup", "verify", "restore", "import-backup", "fyde", "gpucheck", "virgl", "save", "update", "install", "launch", "migrate":
				s.manage(r)
			case "last-good":
				s.restoreGood()
			case "machine-new", "machine-switch", "machine-image":
				s.manageMachine(r)
			case "check-release":
				s.checkRelease()
			case "upgrade":
				s.applyRelease(r.PostForm.Get("tag"))
			case "speed":
				s.testRoutes()
			case "bundle":
				s.bundle()
			case "diagnose":
				s.diagnose()
			case "browse", "vault-browse":
				s.busy = true
				s.status = "请在 Windows 对话框中选择文件夹。"
				go func() {
					p, e := pickFolder()
					s.mu.Lock()
					defer s.mu.Unlock()
					s.busy = false
					if e != nil {
						s.status = "无法打开选择器，请粘贴完整路径。"
					} else if p != "" {
						s.pending = p
						s.status = "确认路径后点击应用位置。"
					} else {
						s.status = "已取消选择。"
					}
				}()
			case "default-location":
				s.changeLocation("")
				s.pending = ""
			case "location":
				if r.PostForm.Get("confirm") == "yes" && r.PostForm.Get("base") != "" {
					s.changeLocation(r.PostForm.Get("base"))
					s.pending = ""
				} else {
					s.status = "请确认目标目录。"
				}
			case "choose":
				p := strings.Trim(strings.TrimSpace(r.PostForm.Get("folder")), "\"")
				if filesExist(p, upstreamFiles...) {
					s.dir = filepath.Clean(p)
					s.status = "项目目录已确认。"
				} else {
					s.dir = ""
					s.status = "没找到完整项目。请选择含 install.ps1 和 launcher 文件夹的 gbos-win-whpx 根目录。"
				}
			case "graphics":
				if openUI("ms-settings:display-advancedgraphics") != nil {
					s.status = "请进入 Windows 设置中的图形设置"
				}
			case "features":
				if openFeatures() != nil {
					s.status = "无法打开 Windows 功能，请从控制面板手动打开。"
				} else {
					s.status = "请在 Windows 功能窗口勾选 Windows 虚拟机监控程序平台。确认后按系统提示重启。"
				}
			case "recheck", "check":
				s.probeHost(hostCheck)
			case "prepare":
				if r.PostForm.Get("review") != "yes" {
					s.status = "请先确认你已检查所选目录中的上游脚本。"
				} else {
					s.run("prepare")
				}
			case "start":
				if r.PostForm.Get("review") != "yes" {
					s.status = "请先确认你信任所选目录中的上游启动脚本。"
				} else {
					s.run("start")
				}
			case "exit":
				if s.exit != nil {
					defer func() { go func() { time.Sleep(350 * time.Millisecond); s.exit() }() }()
				}
				s.mu.Unlock()
				w.Header().Set("Content-Type", "text/plain; charset=utf-8")
				fmt.Fprint(w, "启动器已关闭，可以关闭这个标签页。")
				return
			default:
				s.mu.Unlock()
				http.Error(w, "Bad action", 400)
				return
			}
		}
		s.mu.Unlock()
		dest := "/" + s.token
		switch act {
		case "recycle", "purge", "undelete", "snapshot", "backup", "verify", "restore", "import-backup", "vault-browse":
			dest += "?tab=vault"
		case "pause", "resume", "cancel":
			if r.PostForm.Get("inline") != "yes" {
				dest += "?tab=tasks"
			}
		case "adb-repair", "preview", "hide-preview", "clone-bt", "clone-pastel", "clone-vulkan", "safe-launch", "compact", "grow", "expand", "repair", "rollback", "fyde", "gpucheck", "virgl", "migrate", "shutdown", "restart", "update", "prepare", "start":
			dest += "?tab=tasks"
		case "speed":
			dest += "?tab=downloads"
		case "save":
			if r.PostForm.Get("scope") == "downloads" {
				dest += "?tab=downloads"
			}
		case "check-release", "upgrade":
			dest += "?tab=maintenance"
		case "location", "browse", "default-location":
			dest += "?tab=storage"
		case "choose", "check", "bundle", "diagnose":
			dest += "?tab=tools"
		}
		http.Redirect(w, r, dest, http.StatusSeeOther)
		return
	}
	if r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", 405)
		return
	}
	s.mu.Lock()
	version, _ := os.ReadFile(filepath.Join(s.home, ".version"))
	if len(version) > 10 {
		version = version[:10]
	}
	v := view{MemoryWarning: memoryWarning(s.cfg.RAM), Machine: s.machine(), Machines: append([]instance{}, s.catalog.List...), Fyde: s.activeFyde, Safe: s.safeRun, ConfigNotice: s.configNotice, Pending: s.pending, Report: s.report, Config: s.cfg, Home: s.home, Version: string(version), Installed: prepared(s.home) && filesExist(s.home, "prepared/kernel", "prepared/initrd.gz", "prepared/cmdline.txt", "launcher/launch_googlebook.py"), Path: "/" + s.token, Folder: s.dir, Info: s.hostInfo, Status: s.status, LogDir: s.logDir, Log: tail(s.logfile), Valid: filesExist(s.dir, upstreamFiles...), Ready: prepared(s.dir), Busy: s.busy}
	v.Probing = s.probing
	v.WindowResolution, v.FullResolution = hostResolution(false), hostResolution(true)
	v.Display = s.cfg.resolved()
	if s.activeScreen != "" {
		v.Display = s.activeScreen
	}
	v.Plan = r.URL.Query().Get("plan") == "1"
	s.decorate(&v, r.URL.Query().Get("tab"))
	s.mu.Unlock()
	var buf bytes.Buffer
	if err := page.Execute(&buf, v); err != nil {
		http.Error(w, "Render error", 500)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	_, _ = w.Write(buf.Bytes())
}
func (s *server) run(kind string) {
	dir := s.dir
	if !filesExist(dir, upstreamFiles...) {
		s.status = "先选择完整的项目目录。"
		return
	}
	if kind == "start" && !prepared(dir) {
		s.status = "没有检测到虚拟磁盘和配置，请先准备镜像。"
		return
	}
	cmd, err := s.command(kind, dir)
	if err != nil {
		s.status = err.Error()
		return
	}
	f, err := os.CreateTemp(s.logDir, kind+"-*.txt")
	if err != nil {
		s.status = "不能创建日志：" + err.Error()
		return
	}
	s.logfile = f.Name()
	cmd.Stdout = f
	cmd.Stderr = f
	if err = cmd.Start(); err != nil {
		f.Close()
		s.status = "无法启动：" + err.Error()
		return
	}
	s.busy = true
	s.status = map[string]string{"prepare": "正在准备镜像，页面会自动刷新。首次下载较大。", "start": "启动命令已运行。请到桌面查看 QEMU 窗口。"}[kind]
	go func() {
		err := cmd.Wait()
		_ = f.Close()
		s.mu.Lock()
		defer s.mu.Unlock()
		s.busy = false
		if err != nil {
			s.status = "上游进程失败：" + err.Error() + "。请看下方日志。"
			return
		}
		if kind == "prepare" {
			if prepared(dir) {
				s.status = "虚拟磁盘已准备完成，可以启动。"
			} else {
				s.status = "上游脚本退出，但没有找到完整虚拟磁盘。请检查日志。"
			}
		} else {
			s.status = "启动进程已结束。如没看到桌面，请检查日志。"
		}
	}()
}
func newToken() (string, error) {
	b := make([]byte, 24)
	_, e := rand.Read(b)
	return hex.EncodeToString(b), e
}
func main() {
	if len(os.Args) == 2 && os.Args[1] == "--rescue" {
		if err := rescue(); err != nil {
			reportFatal(err)
			os.Exit(1)
		}
		return
	}
	if len(os.Args) == 3 && os.Args[1] == "--window" {
		windowMain(os.Args[2])
		return
	}
	log.SetFlags(0)
	if len(os.Args) == 2 && os.Args[1] == "--self-test" {
		if err := selfTest(); err != nil {
			os.Exit(1)
		}
		fmt.Println("GBOS-OK", currentVersion)
		return
	}
	if err := runMain(); err != nil {
		reportFatal(err)
		os.Exit(1)
	}
}
func runMain() error {
	root, err := os.UserConfigDir()
	if err != nil {
		return err
	}
	logDir := filepath.Join(root, "GBOS Launcher", "Logs")
	if err = os.MkdirAll(logDir, 0700); err != nil {
		return err
	}
	lock, err := acquireInstance(filepath.Dir(logDir))
	if err != nil {
		if activateExisting() {
			return nil
		}
		return err
	}
	defer lock.Close()
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return err
	}
	defer ln.Close()
	token, err := newToken()
	if err != nil {
		return err
	}
	done := make(chan struct{})
	var closeOnce sync.Once
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	sv := &server{token: token, host: ln.Addr().String(), logDir: logDir, hostCtx: ctx, status: "", command: platformCommand, exit: func() { closeOnce.Do(func() { close(done) }) }}
	sv.loadConfig()
	local := os.Getenv("LOCALAPPDATA")
	if local == "" {
		local = root
	}
	sv.home = filepath.Join(local, "GBOS Launcher", "VM")
	sv.restoreLocation()
	sv.loadMachines()
	sv.reconnect()
	if path, err := os.Executable(); err == nil {
		if err := syncCompanion(filepath.Dir(path)); err != nil {
			sv.record("同目录工具包同步失败，内置安装仍可用 · " + err.Error())
		}
		p := filepath.Join(filepath.Dir(path), "gbos-win-whpx")
		if filesExist(p, upstreamFiles...) {
			sv.dir = p
			sv.status = "已找到同目录下的 gbos-win-whpx。"
		}
	}
	sv.mu.Lock()
	sv.probeHost(hostCheck)
	sv.mu.Unlock()
	if sv.cfg.AutoCheck {
		sv.checkRelease()
	}
	httpd := &http.Server{Handler: http.HandlerFunc(sv.serve), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 30 * time.Second, IdleTimeout: 30 * time.Second}
	errs := make(chan error, 1)
	go func() { errs <- httpd.Serve(ln) }()
	if err := desktop("http://"+sv.host+"/"+sv.token, sv, done); err != nil {
		return err
	}
	select {
	case <-done:
		if sv.desktopDone != nil {
			select {
			case <-sv.desktopDone:
			case <-time.After(time.Second):
			}
		}
		return httpd.Close()
	case err := <-errs:
		return err
	}
}

// Called with s.mu held. Slow PowerShell and Python queries run outside the
// request lock, so a diagnostic refresh never blocks the close-state endpoint.
func (s *server) probeHost(probe func(context.Context) string) {
	if s.probing {
		return
	}
	s.probing = true
	ctx := s.hostCtx
	if ctx == nil {
		ctx = context.Background()
	}
	go func() {
		info := probe(ctx)
		s.mu.Lock()
		defer s.mu.Unlock()
		s.hostInfo = info
		s.probing = false
	}()
}
