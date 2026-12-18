package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

type remedy struct {
	Title, Detail, Tab, Link string
}

const whpxAdvice = "请先重启电脑。若仍未运行，请检查 BIOS 虚拟化、Windows 虚拟机监控程序平台和 hypervisorlaunchtype 启动项。无需重建磁盘。"

func hostBlock(info string) string {
	if strings.Contains(info, "WHPX 未启用") {
		return "请在 Windows 功能中启用 Windows Hypervisor Platform 并重启。"
	}
	if strings.Contains(info, "监控程序未运行") {
		return whpxAdvice
	}
	return ""
}

func fixFor(code string) remedy {
	switch code {
	case "space":
		return remedy{"磁盘空间不足", "请先释放当前磁盘空间再重试。切换位置不会自动搬走已下载的文件。", "storage", "查看存储位置"}
	case "access":
		return remedy{"文件访问被拒绝", "关闭占用文件的程序，确认安装目录可写后重试。", "storage", "检查目录"}
	case "python":
		return remedy{"Python 运行环境未就绪", "检查网络或安装 Python 3.11 及以上版本，再重新检测。", "tools", "检查本机"}
	case "checksum":
		return remedy{"下载校验未通过", "未使用校验失败的文件。请核对镜像版本，或关闭自定义镜像后重试。", "downloads", "检查镜像"}
	case "network":
		return remedy{"下载未完成", "请检查网络或更换线路。恢复镜像将尝试续传，临时组件包需要重新获取。", "downloads", "检查下载线路"}
	case "avx_test":
		return remedy{"客体 AVX 测试未通过", "若标准 XSAVE 测试仍失败，请保留内核日志，暂停硬件启动。尚未测试 OpenGL。", "tasks", "查看日志"}
	case "gl_test":
		return remedy{"OpenGL 初始化测试未通过", "CPU 测试已通过，请检查显卡驱动、QEMU 图形模块与 Windows 图形设置。", "tasks", "查看日志"}
	case "gpu_device":
		return remedy{"QEMU 图形设备不可用", "请将显示后端设为自动。仍不可用可选择软件图形，运行较慢且会切到独立标准盘。", "tasks", "查看日志"}
	case "gpu_tools":
		return remedy{"图形工具准备失败", "请检查网络和缓存目录。重试时复用已校验的工具。", "tasks", "查看日志"}
	case "gpu_build":
		return remedy{"VirGL 差分盘准备失败", "请检查基础盘、临时空间和任务日志。标准用户盘未被替换。", "tasks", "查看日志"}
	case "emulator":
		return remedy{"QEMU 主程序检查失败", "qemu-system-x86_64.exe 未能返回版本，请查看任务日志。", "tasks", "查看日志"}
	case "image_tool":
		return remedy{"磁盘工具检查失败", "qemu-img.exe 未能返回版本，请查看任务日志。", "tasks", "查看日志"}
	case "qemu":
		return remedy{"QEMU 未就绪", "检查下载线路、便携 QEMU 和磁盘工具，处理后重试。", "tools", "查看本机环境"}
	case "disk":
		return remedy{"虚拟磁盘准备失败", "重新安装会校验并复用已有 ZIP。请检查剩余空间和活动日志，已有磁盘不会被覆盖。", "tasks", "查看日志"}
	case "diskbusy":
		return remedy{"无法确认用户盘可用", "请确认上次虚拟机已退出，检查磁盘权限和任务日志后重试。未强制结束任何进程。", "tasks", "查看日志"}
	case "unclean":
		return remedy{"未确认正常关机", "已取消自动重启。再次启动相应磁盘时会先只读检查，检查失败将停止。", "tasks", "查看活动"}
	case "whpx":
		return remedy{"QEMU 无法使用 WHPX", whpxAdvice, "tools", "检查本机环境"}
	case "boot":
		return remedy{"虚拟机进程异常结束", "检查虚拟化状态和日志，保留现有用户盘。", "tasks", "查看日志"}
	case "scripts":
		return remedy{"运行组件准备失败", "请展开任务日志，核对上游脚本下载和解压结果。", "tasks", "查看日志"}
	case "cancel":
		return remedy{"下载已取消", "下次安装将检查已有的 QEMU 和恢复镜像分片。临时组件包可能需要重新下载。", "downloads", "查看下载设置"}
	case "unknown":
		return remedy{"任务未完成", "请查看活动日志中的最后一条错误，再决定是否重试。", "tasks", "查看日志"}
	}
	return remedy{}
}

func (v view) InstallStep() int {
	switch v.Task.Phase {
	case "scripts":
		return 1
	case "qemu", "emulator", "image_tool":
		return 2
	case "image":
		return 3
	case "disk":
		return 4
	case "boot":
		return 5
	}
	return 0
}

func (v view) RoutePlan() string {
	if !v.Config.China {
		return "官方直连 · 单路"
	}
	if v.Config.Mirror != "" && !v.Routes.DirectRecovery {
		return "自定义镜像优先 · 失败回退官方"
	}
	if v.Routes.RecoveryRoute != "" {
		return v.Routes.RecoveryRoute + " · 四路优先"
	}
	return "自动选择 Google 官方线路 · 四路优先"
}
func cacheSize(home, name string) string {
	f, e := os.Stat(filepath.Join(home, "downloads", name))
	if e != nil || !f.Mode().IsRegular() || f.Size() == 0 {
		return ""
	}
	if f.Size() >= 1<<30 {
		return fmt.Sprintf("%.2f GiB", float64(f.Size())/(1<<30))
	}
	return fmt.Sprintf("%.1f MiB", float64(f.Size())/(1<<20))
}

type setupStep struct{ Name, Class string }

func (v view) Steps() []setupStep {
	var rows []setupStep
	for i, name := range []string{"脚本", "运行环境", "镜像", "磁盘", "启动"} {
		class := ""
		if i+1 < v.InstallStep() {
			class = "past"
		} else if i+1 == v.InstallStep() {
			class = "now"
		}
		rows = append(rows, setupStep{name, class})
	}
	return rows
}
