# GBOS Launcher 0.5.0 · Windows x64 测试版

通过 WebView2 独立窗口管理 Googlebook OS 社区虚拟机。基于 [gbos-win-whpx](https://github.com/ArtemPozharov/gbos-win-whpx)，与 Google、Lenovo 无隶属关系。

## 首次体验

1. 建议 Windows 11 x64、16 GB 内存，目标磁盘建议预留 40 GiB。Windows 10 22H2 仍待实机验证。先启用 Windows Hypervisor Platform 并重启，托管模式优先使用 PATH 内 Python 3.10+，缺失时从 python.org 下载并校验便携 Python 3.13.12，仅对启动器子进程生效。若便携部署失败，请准备好 winget 或预装 QEMU。
2. 解压后运行 GBOS-Launcher.exe。确认主页环境信息，在「运行设置」按需修改并保存默认 4 核、6 GB、1280×800，建议给宿主机保留至少一半资源。
3. 阅读上游脚本，确认信任后点「一键安装并启动」。首次下载约 7.8 GB，启动器会先检查 QEMU，缺少组件时可能通过 winget 安装 QEMU，随后上游脚本会修改客体镜像并创建快捷方式。不要关闭进程。执行策略拦截时请先查看日志。
4. 后续点「启动虚拟机」。退出请在客体内关机，再退出启动器。关闭浏览器标签不会结束进程。旧版用户在「环境检查」选择原目录（手动模式需要系统 Python），托管配置和更新只用于新建的托管 VM。

## 独立窗口与存储

默认使用 Windows WebView2。缺少运行库或窗口进程异常退出时尝试打开默认浏览器。如需手动使用浏览器，可设置环境变量 GBOS_BROWSER=1。任务期间关闭独立窗口会尝试转到浏览器，建议先关机或等待任务完成后点击「退出启动器」。

- 首次安装前打开「存储位置」，浏览或填写可信的本机父目录。选择 D:\VirtualMachines 后会使用 D:\VirtualMachines\GBOS Launcher\VM。切换不会搬迁或删除原数据。若已有虚拟机，请继续使用相同位置，切回默认位置可找回默认目录的虚拟机。
- 空间提示是首次安装预算。已有缓存时不会重复套用 40 GiB 门槛。安装和使用期间仍要为用户盘增长预留空间。
- 在下载恢复镜像前检查 qemu-system-x86_64.exe 和 qemu-img.exe 并试运行版本命令。支持 VM 下 qemu 子目录、系统安装目录和 PATH。缺少时先尝试便携部署，失败后调用 winget，可能需要确认 Windows 权限。
- 「环境检查」可生成本地 JSON 诊断摘要，不包含原始执行日志和镜像地址。报告留在日志目录，不会自动上传。

## 任务中心

下载运行组件和恢复镜像时可暂停、继续、取消。响应需等待当前网络请求或分段完成。取消后保留恢复镜像 .part，运行组件下次重新下载。安装便携 Python、校验、写入磁盘和运行虚拟机期间不提供这些按钮。下载速度为本次连接平均值，包括暂停时间。主页面板和任务状态每两秒刷新。

从 0.2.0、0.3.0 或 0.4.0 升级时，先关闭虚拟机并退出旧版，解压到新目录运行。自动沿用原来的托管数据和设置。请勿同时打开两版。

## 更新与测速

- 「运行设置」可开启启动时检查更新，默认关闭。也可在「更新与测速」手动查询。检查会访问 GitHub 官方 Releases API，包含测试版，仅识别 v主版.次版.修订号 和对应的 GBOS-Launcher-v版本号-windows-x64.zip。仅推送源码不会触发更新。
- 点击「下载并安装」后，验证 GitHub API 提供的 SHA-256 与 Windows x64 文件格式。只替换当前 EXE，保留同目录 .v0.5.0.bak 文件。退出后重新打开生效。目标不可写时请手动解压新版。需要回退时，退出后将当前 EXE 移到其他目录，再把备份改名为 GBOS-Launcher.exe。EXE 未签名。
- 「开始测速」并发访问 GitHub 直连、gh-proxy.org、Google 和已填写的镜像。即使关闭加速，主动测速仍会访问这些服务。每条线路最多读取 512 KiB 并检查 ZIP 文件头，速度包含连接耗时。仅在启用加速时，本次会话按两组测试结果调整下载顺序。失败后尝试备选源。更改加速开关、镜像地址或重启会清除测速结果。
- 便携部署下载 [QEMU Windows 11.1.0](https://qemu.weilnetz.de/w64/2026/) 和 [7-Zip 26.06](https://github.com/ip7z/7zip/releases/tag/26.06)，按内置 SHA-256 校验，在临时目录解压，通过版本命令后移入 VM 下的 qemu 文件夹。不会运行 QEMU 安装器。非空目录不会被覆盖。取消下载将停止操作，不会继续调用 winget。启动器 ZIP 不捆绑这些第三方程序。
- 通过测试的范围包括实际 Windows 压缩包内容检查、模拟线路回退、下载校验和临时文件替换。Windows 上正在运行的 EXE 更新和完整 WHPX 启动仍需实测。

## 下载和更新

- 中国区加速默认开启。首装经第三方 gh-proxy.org 获取固定版本源码，失败回退 GitHub。两条线路都核对固定 SHA-256。关闭加速可全程直连。
- Ruby 16452207 恢复包默认尝试 Google 官方四路分段下载，不支持时回退单路。可选填同版本 HTTPS 镜像直链，失败回退 Google。重试会尝试从 .part 续传。始终校验恢复包 SHA-256。没有内置第三方 Google 恢复包托管站。
- 关机后「更新组件」从 GitHub 官方 API 获取上游 HEAD 并下载对应代码，后续启动会运行新版本。仅在信任上游时操作。更新保留 prepared 和 downloads，替换失败尝试回滚，旧代码位于 VM 同级 backup-*。不更新客体系统、QEMU 或启动器本身。
- 默认数据位于 %LOCALAPPDATA%/GBOS Launcher/VM，设置和日志位于 %APPDATA%/GBOS Launcher。镜像地址明文保存。重要磁盘请自行备份。
- 未签名。上游可能开放本机 ADB 端口。不要使用主账号或放入敏感资料。未完成 Windows 实机启动及中国大陆网络测速。

## 开发

Go 1.23+ 和 Python 3.10+。管理脚本嵌入 EXE。Windows 下运行

```powershell
go test ./...
python -B -m unittest
go build -trimpath -ldflags '-s -w -H=windowsgui' -o GBOS-Launcher.exe .
```
