package main

import (
	"net/url"
	"path/filepath"
	"strings"
	"testing"
)

func TestWorkbench(t *testing.T) {
	s := server{host: "localhost", token: "test", logDir: filepath.Join(t.TempDir(), "Logs")}
	s.loadConfig()
	for tab, content := range map[string]string{"": "下一步 · 确认方案", "tasks": "任务日志", "settings": "虚拟硬件", "tools": "Windows 环境", "folders": "开启共享", "share": "互传", "downloads": "下载线路测速", "maintenance": "上游启动脚本", "vault": "快照回收站", "storage": "当前虚拟机目录"} {
		res := send(&s, "GET", s.host, "/test?tab="+tab, "", nil)
		body := res.Body.String()
		_, nav, ok := strings.Cut(body, "<nav ")
		nav, _, _ = strings.Cut(nav, "</nav>")
		if !ok || strings.Count(nav, "<a ") != 4 || strings.Contains(body, "http-equiv") || !strings.Contains(body, content) || strings.Contains(body, "ZgotmplZ") {
			t.Errorf("tab %q", tab)
		}
	}
	if send(&s, "GET", s.host, "/wrong?ui=workbench", "", nil).Code != 404 {
		t.Fatal("unguarded script")
	}
	if r := send(&s, "GET", s.host, "/test?ui=workbench", "", nil); !strings.HasPrefix(r.Header().Get("Content-Type"), "text/javascript") {
		t.Fatal("script")
	}
	s.hostInfo = "WHPX 未启用"
	r := send(&s, "GET", s.host, "/test", "", nil)
	if strings.Contains(r.Body.String(), `value="launch"`) || !strings.Contains(r.Body.String(), "查看环境与修复步骤") {
		t.Fatal("blocked launch")
	}
}
func TestIndependentSettings(t *testing.T) {
	s := server{host: "localhost", token: "test", logDir: filepath.Join(t.TempDir(), "Logs")}
	s.loadConfig()
	for _, data := range []url.Values{
		{"scope": {"downloads"}, "mirror": {"https://example.org/zip"}, "autocheck": {"on"}, "cpu": {"12"}},
		{"scope": {"hardware"}, "cpu": {"8"}, "ram": {"10"}, "screen": {"1600x900"}, "full": {"on"}},
	} {
		data.Set("act", "save")
		send(&s, "POST", s.host, "/test", "", data)
		s.loadConfig()
	}
	if s.cfg.CPU != 8 || s.cfg.RAM != 10 || !s.cfg.Full || !s.cfg.AutoCheck || s.cfg.China || s.cfg.Mirror != "https://example.org/zip" {
		t.Fatal(s.cfg)
	}
}

func TestTCGSettings(t *testing.T) {
	s := server{host: "localhost", token: "test", logDir: filepath.Join(t.TempDir(), "Logs"), hostInfo: "WHPX 未启用"}
	s.loadConfig()
	for _, data := range []url.Values{
		{"scope": {"hardware"}, "tcg": {"on"}, "standardxsave": {"on"}, "noaudio": {"on"}, "cpu": {"2"}, "ram": {"4"}, "screen": {"960x540"}},
		{"scope": {"downloads"}, "china": {"on"}},
	} {
		data.Set("act", "save")
		send(&s, "POST", s.host, "/test", "", data)
		s.loadConfig()
		if !s.cfg.StandardXSAVE || !s.cfg.TCG || !s.cfg.NoAudio || s.cfg.Screen != "960x540" {
			t.Fatal(s.status)
		}
	}
}

func TestDeviceSaveAndUpgrade(t *testing.T) {
	s := server{host: "localhost", token: "test", logDir: filepath.Join(t.TempDir(), "Logs")}
	s.loadConfig()
	if s.cfg.SoftwareGPU || s.cfg.Battery {
		t.Fatal("unexpected device defaults")
	}
	for _, data := range []url.Values{
		{"scope": {"hardware"}, "virgl720": {"on"}, "diskthread": {"on"}, "standardxsave": {"on"}, "cpu": {"4"}, "ram": {"5"}, "screen": {"2560x1440"}, "tablet": {"on"}, "rng": {"on"}, "mac": {"02:11:22:33:44:55"}, "nic": {"e1000e"}, "backend": {"sdl"}, "battery": {"on"}},
		{"scope": {"downloads"}, "china": {"on"}},
	} {
		data.Set("act", "save")
		send(&s, "POST", s.host, "/test", "", data)
		s.loadConfig()
		if !s.cfg.DiskThread || !s.cfg.VirGL720 || !s.cfg.StandardXSAVE || !s.cfg.Tablet || !s.cfg.RNG || !s.cfg.Battery || s.cfg.NIC != "e1000e" || s.cfg.Backend != "sdl" || s.cfg.MAC != "02:11:22:33:44:55" {
			t.Fatal(s.cfg, s.status)
		}
	}
	s.cfg.MAC = "ff:ff:ff:ff:ff:ff"
	if s.cfg.valid() {
		t.Fatal("broadcast MAC accepted")
	}
}

func TestLowResolutionAndGraphicsControls(t *testing.T) {
	s := server{host: "localhost", token: "test", logDir: filepath.Join(t.TempDir(), "Logs")}
	s.loadConfig()
	page := send(&s, "GET", s.host, "/test?tab=settings", "", nil).Body.String()
	for _, want := range []string{`value="960x540"`, `name="diskthread"`, `name="virgl720"`} {
		if !strings.Contains(page, want) {
			t.Fatal(want)
		}
	}
}
