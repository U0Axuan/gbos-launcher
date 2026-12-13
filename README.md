# GBOS Launcher

给 Windows 台式机用的 Googlebook OS 社区虚拟机启动面板。参考 Reims-Go 的使用流程，但没有复用其代码。界面在本机默认浏览器打开，仅监听本机，不依赖在线服务。这个工具不是 Google 官方产品，也不是新的模拟器。

## 使用

1. 运行 GBOS-Launcher.exe。建议 Windows 10 21H2 或 Windows 11 x64、16 GB 内存和 40 GB 可用磁盘。安装 Python 3.10+ 并加入 PATH。
2. 在 Windows 功能中开启 Windows Hypervisor Platform（WHPX），按提示重启。启动器只检查，不替你开关系统功能。
3. 打开 [gbos-win-whpx](https://github.com/ArtemPozharov/gbos-win-whpx)，从 Code 下载源码 ZIP，解压后把含 install.ps1 的完整文件夹路径粘贴到面板；也可把项目放在 EXE 同目录的 gbos-win-whpx 子文件夹。
4. 检查你所选目录的上游脚本，再勾选确认，点「准备镜像」。上游可能通过 winget 安装 QEMU，并从官方服务器获取恢复镜像。若脚本被 Windows 策略拦截，不关闭防护，先查看日志。
5. 镜像准备好后再次勾选确认，点「启动 Googlebook」。默认普通渲染，初版不配置 WSL 或 VirGL。关闭虚拟机请通过虚拟机窗口，之后在面板点「退出启动器」。

## 范围与风险

- 不分发恢复镜像、不修改分区、不安装双系统、不提升进程权限、不修改执行策略。
- 上游会修改客体镜像以适配虚拟硬件，并可能配置本地 ADB 端口。这不是原厂环境。测试时不要登录主账号或放私人文件。
- 这个项目只运行你选择并确认的本地上游脚本，不自动下载或执行第三方脚本。默认没有独立的镜像下载器、暂停、快照、设备模拟或签名。
- 首版尚未在实体 Windows 电脑上验证完整镜像下载或 Googlebook 启动；GitHub Actions 的构建和冒烟测试不等于实体机验证。
- 下载进度和失败信息取决于上游日志；关闭浏览器标签不会退出启动器，请在面板点退出。

## 构建

需要 Go 1.23 或更新版本，无第三方运行库。用 Go 在 Windows 运行以下命令，或从 GitHub Actions 成功的构建中取 GBOS-Launcher-windows-x64 构建产物：

```powershell
go test ./...
go build -trimpath -ldflags '-s -w -H=windowsgui' -o GBOS-Launcher.exe .
```
