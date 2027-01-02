# 2026-12-13
基于 3df6f4e。managed.go 调用内嵌 manager.py，page.html 保留旧版手动入口。
通过 Python 四项模拟测试、固定上游 ZIP 真实解压、Go 测试和 Windows amd64 交叉构建。
接下来在 Windows 实机验证安装、重启与用户盘保留，记录日志和下载耗时。未完成项见 TASKS.md。

## 0.3.0
基于 fae722e。runtime.go 负责便携 Python，task.go 与 manager.py 交换任务状态。修复 Chromium 表单 Origin 为 null 导致 403。Go race、vet、5 项 Python 测试、官方 Python 包解压及 Windows amd64 交叉编译通过。Chromium 用模拟主机和下载进度检查四页、保存以及暂停、继续、取消。真实 Windows 和大陆下载性能仍待验证。

## 0.4.0
基于 95a4eb5。desktop_windows.go 管理独立窗口和目录对话框，storage.go 管理位置和报告。Go、Python 和 Chromium 模拟环境检查通过。Windows 交叉编译不覆盖真实桌面交互。下一步执行 TASKS.md 的实机验收。

## 0.5.0
基于 1e44ee9。manager.py 增加便携部署，routes.go 测速，update.go 检查 GitHub Releases 和更新主程序。Windows 构建、Go race、11 项 Python 测试及六页 Chromium 检查通过。真实 QEMU 安装包通过上游 SHA-512 核对，使用 Linux 7zz 解包并检查固件、DLL 与主程序。已在云环境试跑测速和版本查询。待实机验证内容见 TASKS.md。尚未创建公开 Release。

## 0.6.0
基于 7a67c6a。vmops.py 嵌入启动器，沿用上游 dry-run 参数，禁用托管 ADB 转发。Python 3.11+ 满足上游 hashlib.file_digest 需求。Linux QEMU 10.0.13 + 最小 Linux 测试客体通过浏览器重启和关机测试，两次捕获 ACPI power event。使用真实 QCOW2 在迁移后移走源目录，核对基础盘和用户盘内容成功。上游脚本用测试素材验证 dry-run。Windows 交叉编译和 WHPX 实测须区分，尚未启动 Windows Googlebook。测试报告以 TASKS.md 实机清单为准。

## 0.7.0
基于 320a084。vault.py 和 vault.go 管理标准用户盘快照及备份。使用 qemu-img、qemu-io 和 Chromium 跑通创建、校验、恢复、导出、导入，核对数据，覆盖替换失败和迁移后读取。22 项 Python 测试通过。上游脚本 dry-run 已确认 virtio-gpu-gl-pci、SDL gl=on 和独立 VirGL 用户盘。测试环境为 Linux，Windows 实机范围见 TASKS.md。

## 2026-12-14 · 0.8.0
基于 9013eb6。exchange.go 和 page.html 提供限时互传，vmops.py 采集资源，vault.py 管理快照回收站。24 项 Python 测试通过，含真实 QCOW2 移回后校验和异常目录保护。Go 测试与竞态检查、Windows x64 交叉构建通过。真实 QEMU TCG Linux 客体通过默认用户网络双向交换文件，启动器运行状态使用测试数据。Chromium 检查 8 页窄屏布局。下一步见 TASKS.md，尚未实测 Windows WHPX 和 Googlebook。

## 2026-12-14 · 0.9.0
基于 158da19。folder.go 使用 os.Root 和独立回环监听器提供 WebDAV，main.go、managed.go 管理启停，page.html 提供共享目录入口。构建最低 Go 1.26。folder_test.go 覆盖认证、路径、权限、原件保护与撤销。Linux 上模拟托管 PID，rclone 通过本机回环代理使用客体 Host，读中文文件，上传 35 MiB 并比对，改名与删除成功。Chromium 运行 UI 测试，Go 竞态、24 项 Python 测试及 Windows x64 交叉构建通过。尚未在 Windows 或真实 Googlebook 上挂载，后续见 TASKS.md。

## 2026-12-14 · 0.10.0
基于 d1200e2。page.html、workbench.js、task.go 实现三入口、局部更新和活动记录。managed.go 分开保存硬件与网络设置，保留旧提交格式。workbench_test.go 校验导航、脚本访问、阻塞状态和分区设置。通过 Go 竞态检查、Linux / Windows vet、Windows amd64 GUI 和测试二进制交叉构建、24 项 Python 测试。Chromium 测试使用模拟任务数据，验证三种状态下 10 个路由窄屏、30 秒编辑焦点与选区、模拟下载转运行再转关机且保留活动面板。rclone 回环测试完成中文文件读取、35 MiB 上传比对、改名和删除。尚未实测 Windows WebView2、WHPX、Googlebook 客体及大陆网络。下一阶段见 TASKS.md。

## 2026-12-14 · 0.11.0
基于 89221c6。install.go、page.html 增加首装确认、五阶段进度与恢复建议。manager.py 在服务器忽略 Range 时保留旧分片，支持 416 完整包校验及明确回退提示。storage.go 避免部分下载绕过空间预警。通过 29 项 Python 测试、Go 竞态、双平台 vet、Windows GUI 和测试程序交叉构建。Linux 本地 HTTPS 5 MiB 测试，首个端点忽略 Range 后中断，备用端点从原 2345678 字节处继续，最终逐字节一致。Chromium 模拟 8 个场景，1190 和 390 px 宽度通过。Windows 可选功能、WHPX、真实 Googlebook 安装和大陆网络仍待验证。下一阶段见 TASKS.md。

## 2026-12-14 · 0.12.0
基于 e1e1023。connections.go、folder.go 管理目录收藏、访问统计与凭据轮换。main.go、task.go、page.html 和 workbench.js 提供只读重开与状态局部刷新。Go 竞态、Linux 与 Windows vet、Windows x64 GUI 和测试程序交叉构建、29 项 Python 测试通过。Chromium 与 rclone 使用模拟托管进程、真实本地 WebDAV 服务，验证中文路径、35 MiB 文件比对、移动、删除、轮换后旧密码返回 401、新密码读取、同端口只读重开和窄屏。Go 测试覆盖端口被占、收藏隔离及上限、凭据不落盘。待验证 Windows WHPX 与真实客体挂载，详见 TASKS.md。

## 2026-12-14 · v0.13.0（基于 d2aac4d）

- vmops.py 与 test_shutdown.py 增加关机事件确认及异常恢复测试。Linux QEMU TCG 测试客体关机和宿主 QMP quit 均返回 0，只有前者判为正常。Python 31 项通过。
- config.go、stability.go、update.go 处理配置备份、单实例、更新前后自检与回退。Go race、两平台 vet、Windows 测试编译、Linux 自检通过，重点测试重复 20 次通过。Chromium 模拟恢复提示，检查桌面和窄屏布局。
- 下一步按 TASKS.md 实测 Windows 10/11 上的更新和 WHPX 关机恢复。尚未验证真实 Googlebook 客体和大陆网络。

## 2026-12-14 · v0.13.1（基于 b2699a1）

- manager.py 通过 .gbos-pending 恢复中断的组件替换，test_interruption.py 覆盖强制退出和二次回滚中断。vmops.py 限制建盘和读取启动参数的等待时间。folder.go 增加上传同步。
- python3 -B -m unittest discover -v 通过 34 项。go test -race -count=1 ./... 通过 27 项，设置 GBOS_TEST_NATIVE 和 GBOS_TEST_EXE 分别指定 Linux 和 Windows 构建。5 项重点用例另跑 20 轮。双平台 go vet、Windows 测试编译通过。
- Linux 下 QEMU_SHARE=/usr/share python3 -B tests/qemu_smoke.py 使用 QEMU 10.0.13、SeaBIOS、TCG、qemu-img 和 qemu-io，覆盖关机来源、锁占用与释放、QCOW2 校验。故障用例会输出预期的锁冲突和磁盘头截断错误。
- 本地 HTTPS 断流换源和实际 TCP 上传断线重传通过。Chromium 1190/390 px 模拟配置及异常关机提示通过。
- 后续按 TASKS.md 验证 Windows、真实 Googlebook、大陆线路与完整恢复镜像。强制退出测试不覆盖物理断电。

## 2026-12-14 · v0.13.2（基于 d5b3af0）

- desktop_windows.go、window.go 使用主屏工作区和系统 DPI，接收跨屏缩放通知。winres/build.sh 生成 amd64 资源。page.html 和 workbench.js 分离滚动区，设置模态侧栏及焦点恢复。
- 读取最终 PE 确认图标组 101 包含 16、32、48、64、256 像素及 permonitorv2 声明。Go 28 项 race、Python 34 项、go vet、Windows 测试编译、EXE 资源和 ZIP 检查通过。
- Chromium 以模拟数据覆盖 1174×617、974×474、813×378、390×600、1190×800 视口，每组 12 个页面或状态。检查横向溢出、导航位置、主操作可见性、面板关闭和焦点恢复。
- 尚待 Windows 10/11 复核任务栏、WebView2 字体与跨屏行为。当前测试仅涉及启动器，未修改 Googlebook 客体显示设置。

## 2026-12-14 · v0.13.3（基于 1ff2bab）

- desktop_windows.go 和 window.go 保存并约束窗口位置，关闭时查询任务状态，双开时尝试恢复已有窗口。page.html 和 workbench.js 增加系统深色模式、底栏与导航键盘操作。
- 31 项 Go race 测试和 34 项 Python 测试通过。Windows x64 交叉编译、测试编译、资源检查、双平台 vet、Linux 自检通过。窗口测试覆盖副屏负坐标、屏幕断开、DPI 变化、损坏记录与状态接口。
- Chromium 模拟任务，5 种视口各 12 个页面或状态，检查深浅模式、方向键、顶栏定位、操作区溢出和面板焦点。未连接 Windows 桌面，下一步按 TASKS.md 验证原生窗口消息和系统主题。

## 2026-12-14 · v0.14.0（基于 85ed121）

- tray_windows.go 与 desktop_windows.go 接入 Windows 托盘、标题栏系统菜单和后台通知。保留系统窗口边框与独立导航。前端压缩首页，切换后台暂停状态轮询。main.go 异步检测本机环境。resolution.go 只在传入管理脚本前解析自动分辨率，不改写配置。
- Linux 下 Go race 33 项及 Python 34 项通过。Windows x64 EXE 与测试程序编译、双平台 go vet、Linux 自检、PE 资源检查、Linux QEMU TCG 关机及磁盘验证通过。
- Chromium 模拟 5 种视口 × 12 个状态，验证导航、面板、窗口和全屏分辨率预览。模拟挂起 2.4 秒无 fetch，恢复 500 毫秒内一次 fetch。没有测量 Windows 内存、CPU 或启动耗时。
- 未完成 Windows 原生集成验收。下一步按 TASKS.md 验证 Windows 10/11、Explorer 重启和 Googlebook 实际显示模式。

## 2026-12-14 · v0.14.1（基于 366faf1）

- 用户实测 QEMU 11.1.0 仅 0.1 MiB/s。原版本 QEMU 只走单路，线路测速未覆盖。manager.py 新增四路分段、连续写入、校验及单路回退，保留旧 .part 名称。routes.go 追加 QEMU 直连测速，task.go 及 page.html 展示文件级估时。
- 从 qemu.weilnetz.de 实际下载 206615928 字节，四路测试约 204.25 秒，完整 SHA-256 与 QEMU_HASH 一致。追加分段接收统计后，使用最终代码从 202421501 字节位置续传，重新核验成功。网络环境不同，不与用户速度直接比较。
- Go race 35 项和 Python 41 项通过，Windows x64 构建与测试编译、双平台 vet、自检、PE 与压缩包校验通过。模拟 9 MiB、0.1 MiB/s 在 5 种布局检查当前文件约 31 分钟，页面和后台轮询回归通过。
- 待 Windows 大陆线路、WHPX 与完整镜像的首次安装验收。没有新增第三方 QEMU 镜像。

## 2026-12-14 · v0.14.2（基于 a3a6ab6）

- 用户实机在 ZIP 校验完成后因 install.ps1 执行策略失败。manager.py 改用已验证缓存、Python 隔离进程调用上游 prepare_image.py 和显示补丁、qemu-img 转换和比对。不会修改执行策略。非空的不完整 prepared 会中止。修正下载末尾四舍五入提前显示 100%。
- 新增 test_disk_install.py 验证缓存命中零下载、歧义归档、已有用户盘保护和补丁失败清理。Go race 35 项、Python 45 项通过。Linux 下以小型合成数据测试上游 28a4878 写盘函数、真实显示补丁和 qemu-img 独立转换，删除临时 RAW 后逐字节读回通过。QEMU TCG 回归、Windows 测试编译和构建、双平台 vet、ZIP 摘要与嵌入脚本检查通过。
- 下一步验证 Windows 10 19045 完整 Ruby 镜像和 WHPX 桌面启动。旧项目手工准备流程仍依赖 PowerShell。

## 0.14.3 · 2026-12-14

用户反馈 QEMU 11.1.0 创建用户盘后报 WHPX No accelerator found，随后出现 No space left on device。已在 platform_windows.go 增加 WHvGetCapability 运行状态查询，manager.py 在下载恢复镜像与托管启动前用同一个 QEMU 执行无盘预检，vmops.py 回传退出日志末尾并识别加速器错误。没有自动修改 BCD 或删除磁盘。

通过 Go 36 项、Python 48 项、双平台 vet、Windows amd64 交叉编译、原生自检及 ZIP 校验。Linux QEMU 验证 TCG 暂停退出、不可用 WHPX 错误分类、关机和磁盘检查。待 Windows 10 实测 WHPX 可用及不可用两种环境、重启后启动原用户盘。

## 0.14.4 · 2026-12-14

Windows 19045 实机日志显示 WHPX 运行中，两个 QEMU 11.1.0 版本检查均成功，额外的 probe_whpx 在 communicate 等待 15 秒超时。manager.py 移除这次无盘进程，保留原生 WHPX 检查、组件版本检查及实际启动监控。storage.go 增加故障分类、本地磁盘工具和待检查状态，识别便携 Python。未采集原始日志及主机路径。

通过 Go race 37 项、Python 49 项、双平台 vet、Windows amd64 交叉编译、自检、Linux QEMU 关机及磁盘集成测试。已核对 Windows ZIP 内 EXE 哈希、版本与预检函数移除。待 Windows 10 使用原有用户盘验证启动及 QMP 关机。

## 0.14.5 · 2026-12-14

实机串口日志显示 init 在约 4.8 秒执行 c5 f8 57 c0 时触发非法指令和内核崩溃。该指令解码为 vxorps。尚未确认是宿主 CPU、虚拟化层还是客体扩展状态导致。新增可选 TCG max 模式，默认沿用 WHPX。活动面板识别此类崩溃并停止展示正常运行状态。测试覆盖设置持久化及两种启动参数。

Go race 38 项、Python 50 项、双平台 vet、Windows amd64 交叉构建、原生自检和 ZIP 校验通过。Linux QEMU Q35 小型客体执行 AVX 及 YMM 写入通过，关机及磁盘集成通过。Windows TCG 实机及 Android 桌面尚未验证。

## 0.14.6 · 2026-12-14

3700U 实测 TCG 到达部分动画，关机超时后 Windows 管道错误覆盖退出原因。改用无缓冲 QMP 管道，处理部分写入及断管，保留未确认关机的磁盘检查标记，区分关机与重启超时。增加 960×540 和关闭声卡选项，默认不变。

Go race 38 项、Python 52 项、双平台 vet、Windows amd64 交叉编译、原生自检、Linux QEMU AVX 及关机与磁盘保护测试、ZIP 完整性校验通过。Windows 断管为模拟测试。尚未验证桌面启动、实际帧率及 WHPX AVX 故障，未启用 GPU 加速。

## 0.15.0 · 2026-12-14

增加 WHPX / TCG 小客体 AVX 与 OpenGL 初始化测试、Windows 适配器枚举和图形设置入口。托管 VirGL 路径检查 QEMU 设备、显示及 GL 参数，确认后使用 WSL 从已校验恢复包生成独立差分盘。脚本限定上游版本及构建步骤摘要。标准启动行为保持不变。

Go race 38 项、Python 58 项、双平台 vet、Windows 交叉编译、原生自检、Linux QEMU TCG AVX、关机和磁盘测试通过。使用固定上游脚本和模拟 WSL 产物进行差分盘集成测试，真实 qemu-img 检查和 qemu-io 回读通过，基础盘哈希不变。尚未实测 WSL EROFS 构建、Windows OpenGL 窗口、Android Mesa 和各厂商 GPU，3700U WHPX 客体 AVX 问题仍待验证。

## v0.15.0 测试版发布检查
原提交的 Windows CI 在两项目录共享测试中拒绝了临时路径。两项测试统一先解析临时目录的实际路径，保留生产环境的目录校验。Windows 附件必须通过本次 CI 和自检后方可发布。

## 0.15.1 · 2026-12-14

移除 wsl.exe、发行版发现、apt 安装与重新解压恢复 ZIP 的构建路径。gpu_builder.py 从 Debian 软件包提取内核、BusyBox、erofs-utils 和运行库。共 14 个文件约 38.1 MiB，支持国内镜像和校验缓存。通过已有 QEMU 启动无网络、768 MiB 临时客体，只附加差分盘中受限的 GBVENDOR 区域与临时工作盘，成功后保留独立 overlay。默认启动仍使用原标准盘。

本地 Go race 38 项、Python 60 项、双平台 vet、Windows 交叉编译、启动器自检和 Linux QEMU 测试通过。额外使用上游 28a4878357 的真实 Mesa 与 plat_file_contexts、合成 GPT 和测试 vendor 分区完成临时客体构建。回读 EROFS 验证 EGL 配置、libgallium 文件内容与基础盘哈希。未验证真实完整 Ruby 镜像、Windows VirGL 桌面和显卡负载。

## 0.15.2 · 2026-12-14

用户提供的 6.12.74 内核日志显示 XSAVE consistency problem: size 832 != kernel_size 576。旧 BIOS 探针自己设置 XCR0，未覆盖 Linux 初始化。增加关闭压缩格式的实验选项，默认关闭，仅对 WHPX 生效。实际内核加临时 PID 1 先验证 AVX 和 YMM，成功后再验证 GL 初始化。现有磁盘和原 cmdline.txt 不改写。

使用上游固定内核、Linux TCG 四核跑通默认及 noxsaves clearcpuid=321，noxsave 负例复现 init 非法指令。未在 Windows WHPX 重现具体大小差异，仍需实机验证。Go race 38 项及 Python 62 项通过，首次本地 Go 测试两项路径断言因 TMPDIR 含 .. 失败，改用规范绝对路径后通过，未放宽校验。双平台 vet、Windows 交叉编译、自检、ZIP 校验、QEMU 关机及磁盘检查通过。

发布准备：Windows x64 构建 49285181869 通过，发布流程锁定产物 16750918484，发布后回下载校验。

## 0.15.3
标准 XSAVE 在 Ryzen 3700U 上仍报 832 != 576。升级至 20261213 Windows QEMU，独立版本目录，取消旧版选择。每日比对上游日期和摘要。Windows 部署及实机 WHPX 分别验收。

Windows CI 49445455246 实际部署 20261213 包，VERSION 与两个程序均为 11.1.94（v11.2.0-rc4），确认 VirGL 设备与 SDL 可枚举。按二进制结果校正官网历史记录中的版本差异并增加 VERSION 校验。64 项 Python 测试、Go race 和交叉编译通过。未实测宿主 WHPX。

## 0.16.0 · 2026-12-15

实机反馈 11.1.94 + WHPX 标准 XSAVE + VirGL 可运行。保留 XSAVE 配置，首页改用 VirGL。区分两条用户盘链，快照、恢复、迁移和异常退出检查同步更新。新增硬件选项、临时运行和 FydeOS 试用。
Android 6.12.74 内核探针实测 CONFIG_ACPI_BATTERY 和 CONFIG_TEST_POWER 未启用，电源目录为空。可选 ADB 模拟接电并读回确认，未在用户电脑验证。
Windows CI 49473056020 通过实际 QEMU 固件、QMP、SDL 枚举和平台工具校验。使用空白 GPT 测试盘进入 UEFI Boot Manager，未验证 FydeOS 桌面。Linux 实测关机、在用磁盘阻断、QCOW2 损坏检测、VirGL 快照隔离恢复和整机迁移通过。71 项 Python 测试通过。

## 0.17.0 · P0 第一轮
多实例按目录隔离、显卡驱动变更后重新探测、QMP 暂停/继续/预览、诊断包、脚本回滚、关机磁盘压缩与扩容已接入。Android 工具在 49474108281 构建并通过 APK 签名检查。Linux QEMU 实测 stop、cont、screendump PNG，73 项 Python 测试与 Go race 通过。待 Windows 集成验证、Android 实机互传验证。仅支持进程内暂停。

0.17 回归补充：核心提交 d1b4396 的 Windows/Linux CI 与上游 QEMU 工作流通过。新增并行共享、预览进程绑定、渲染探测与电量隔离回归。74 项 Python 测试通过。安全启动保留临时写入偏好。

## 0.18.0 · 2026-12-15
桌面导航及实例操作重排。FydeOS 接入官网双版本和本地镜像，移除 GBOS 安装限制及无关选项。直传默认关闭，绑定当前 PID 和本机来源。预览操作返回活动面板。
本地通过 79 项 Python 测试、Go race、Linux/Windows vet、JS 语法、Windows x64 交叉构建与 PE 校验。QEMU 实测 QCOW2、暂停继续及 PNG。Chromium 检查 1174×617、974×474、813×378、390×600 下 10 个页面和新建、修改镜像来源。压缩下载和 ADB 使用模拟数据，实机验证待办见 TASKS.md。

## 0.19.0 · 2026-12-15
Guest Tools 0.2 由工作流 49479156890 构建，签名、校验后嵌入 EXE。启动器支持按会话允许文字同步、ADB 安装工具及接收区局部刷新。增加剪贴板协议、Windows 专用 CI 和预览超时回归。Go race、两平台 vet、79 项 Python、Windows x64 交叉构建及 PE 检查通过。真实 QEMU 验证暂停、继续、PNG、无人查看自动释放和磁盘测试。尚未在真实 Android 桌面和 Windows 之间联调。

Windows CI 49479832902 检出同次写入在关闭剪贴板前后序号从 2 变为 5，可能产生回传。改为 CloseClipboard 完成后记录序号，保留原 CI 断言。浏览器三种窗口尺寸通过收件区刷新、未发送内容保留及同步停止检查。

## 0.20.0 · 2026-12-15
0.19 Windows 复验 49480037514 通过，包括原生中文剪贴板往返。0.20 依据上游 28a4878357 的末尾 userdata 布局增加新建容量选择，不修改已有镜像。仅操作临时安装树，主备 GPT 校验不通过则中止。其他实例的恢复包通过 SHA-256 后只读复用。84 项 Python 测试、Go race、双平台 vet、Windows 交叉构建与 PE 检查通过。使用合成布局在 qemu-img 下验证 5 档容量和损坏拒绝。QEMU 磁盘和暂停、继续、截图及自动停止通过。4 种浏览器尺寸测试了 64 GiB 新建、修改为 128 GiB 及 FydeOS 来源切换。未运行完整 GBOS 大镜像。

## 0.21.0 · 2026-12-15
Android 工具 0.3 经工作流 49530540599 构建和签名检查，已嵌入 Windows 程序。双端授权后才启用 PNG 通道，支持 Windows BI_RGB、临时只读 URI、超限拒绝和去回传。已测试跨会话拒绝、图片读写、异常格式、权限降级、收件区刷新保留草稿和 3 种窗口尺寸。84 项 Python、Go race、双平台 vet、JS、交叉构建、PE 与真实 QEMU 磁盘、暂停、继续、PNG 和预览释放通过。Windows 原生剪贴板由 CI 单独验证，真实 Android 桌面和应用兼容性待验证。

## 0.22 · 阶段一
- 在 manager.py / gpu_builder.py 实现快照、副本校验、GPT 双表调整、隔离维护客体、文件系统容量复核和替换。测试见 test_growth.py 和 tests/grow_smoke.py。
- 完整文件系统测试需要联网获取锁定的 Debian 工具，交由 Linux CI 跑。下一步验证 QMP 保存和恢复。

## 0.22 · 阶段二
- tests/sleep_smoke.py 本地 QEMU TCG 实测暂停、savevm、进程退出、拒绝错误配置、另一个进程恢复及消耗快照通过。WHPX/VirGL 需对应设备支持保存，拒绝时继续保留当前进程。
- CI 验证 ext4 扩容和原文件读取通过。F2FS 工具使用同一程序的不同名称，补齐 resize.f2fs 入口后复测。

## 0.22 · 阶段三
- Linux CI 隔离客体通过 ext4、F2FS 实际扩容，ext4 读回测试文件。继续扩大覆盖到快照恢复和整盘比较。修复旧的关机模拟测试缺少 QEMU 文件的问题。
- 休眠增加退出前二次确认、配置保护、拒绝测试和 Windows QEMU 进程恢复测试。修正 QEMU 的快照 ID 可为 --。
- 自动显示后端下 SDL 初始化失败尝试 GTK，保持加速器不变。缓存记录实测后端，异常退出后强制重测。

## 0.22 · 阶段四
- 完整磁盘维护流程已在 Linux CI 通过，涵盖快照、扩容、还原和与原基础盘比较。Windows 便携 QEMU 第一次恢复后收到 running，但随后退出测试超时。调整恢复握手顺序，并增加恢复后二次暂停确认。
- 加速实测追加隔离临时 AVX 盘，按本机配置执行保存、恢复和指令检查。无图形 TCG 本地验证通过，不能代替真实 WHPX + VirGL。

## 0.22 · 阶段五
- Windows 复测已确认恢复后可二次暂停，测试退出指令仍与周期查询相邻。改为事件驱动、5 秒补查，临时探测单独等每条 QMP 回复。增加界面休眠状态和扩容入口测试。

## 0.22 · 验收断点
- Windows 上游任务 49534188902 通过。使用便携 QEMU、TCG 和临时盘，验证恢复后执行 AVX，另测运行、暂停、保存、退出、第二进程加载、继续、再次暂停、退出和 QCOW2 校验。
- 任务 49534188923 通过。Linux 实际维护虚拟机分别扩大 ext4 与 F2FS，恢复扩容前快照并逐块比较，ext4 校验原文件。89 项 Python、Go race、Windows 构建自检、Linux QEMU 会话测试通过。
- 1174×617、813×378、390×600 Chromium 静态状态验证三个按钮在窗口内。维护页和底栏改用 currentVersion。
- 尚缺真实 WHPX + VirGL 桌面、真实 userdata 以及 Android 前台权限、跨应用剪贴板、共享与拖放的整机回归。虚拟化 CI 结果不能替代物理机测试。下一步在两台目标设备上先做加速环境实测，再用独立备份副本验证操作。

## 2026-12-16 · v0.22.0 正式发布
沿用 Windows 构建 49534546873，附 Guest Tools 0.3。发布任务核对正式通道、标签和回下载摘要。保留原 P0 实机验收项。

## 0.23 · 下载
扩展 GitHub、Debian、Python 与恢复包候选线路，增加公开入口探测。Go 测试通过。FydeOS PC 官网 23.2 摘要已更新。

## 0.23 · 持久化安装与预览签名
新建独立 SATA 系统盘，安装镜像从临时 USB 启动，从系统盘启动不读取原镜像。试用不挂载系统盘。已排除探测失败的线路。签名改在隔离 Linux 作业使用一次性密钥，单独校验，不把证书装入用户系统。

## 0.23 · FydeOS 快照
关机快照与备份按实例和系统分开存放。使用临时 QCOW2 写数据、建立恢复点、修改、恢复、读回及异常标记拒绝通过。改用独立签名验证，终止旧的交互式 CI 签名测试。

## 0.23 · 自动选线与 Windows 首次启动
14 个公开下载地址读取文件头成功。自动选线只访问固定 Google 地址，保留指定来源和缓存优先权。92 项 Python 测试及 Go 测试通过。Windows 实际 PC 镜像首次测试到达 UEFI USB，之后控制管道断开。允许客体自行重启并复测，保留截图及 QMP 事件。自签名仅适用于预览，不改变主机证书信任设置。

## 0.23.0 · 2026-12-18 验收断点
构建 50208752450 全部通过，签名指纹及自测通过，Windows 信任状态 UnknownError。预览 ZIP SHA256 95dc5ade5ada07209b91c5ac883cac2d588f55d3b7b05d494bb8364370780d78。
FydeOS Windows TCG 作业 50208524924 验证 7314946560 字节 Intel 镜像及盘挂载隔离。第 15/60/120/200 秒均为 UEFI 画面，约第 194 秒 guest-reset。未通过桌面验收，保持实验状态。下一步定位 EFI 到内核的交接，比较 SATA 与 USB 引导，并在 WHPX 下复核。

## 0.24.0 · 动态布局
四种窗口宽度下逐帧检查活动入口、页脚、主进度条、抽屉进度条和控制按钮。用 GBOS_LAYOUT_DIR 指向临时目录，go test -count=1 -run TestLiveLayout 生成页面，python tests/live_layout.py 驱动 Chromium。复测通过。签名优先读取 Windows 仓库证书，若两项均未配置则标注本次构建专用证书。FydeOS 保留实验标识。

## 0.24.0 发布验收
构建 50563822637，发布 50564029441。正式版 Latest 及附件重新下载校验通过。构建专用自签名，未获得固定证书。SHA256 343963ac1edfc53da7fd2116a009bc62b15c203c3bec59f341c332913741a39f。Go race、Windows 自测、Python 92 项、QCOW2、休眠恢复与会话控制通过。FydeOS 桌面验收仍未通过。

## 0.25.0 共享体验
Guest Tools 0.4 构建 50565993678，已校验并嵌入。端口 17835 仅在共享时监听本机回环。8 位配对码一次有效，3 分钟或 5 次尝试后作废。实例级凭据与 WebDAV 独立。主机侧 TestHostFilesLifecycle 覆盖配对重试、目录和文件访问、禁止越界、写入权限、停止、重启和撤销。1174、813、390 宽度检查无横向溢出。

## 0.25.0 体验包验收
Windows 构建 50566510848 完成，已校验 EXE、APK 和 ZIP，程序图标、DPI、签名后自测通过。ZIP SHA256 为 677f9c8dac1e277335bac9378a06634fb3b1a72a2720fd70c01d37e87446bc19。本地 Go race、Windows vet、Python 92 项和动态布局测试通过。
Android 15 API 35 测试 50566921425 成功。实际安装 0.4 APK，在应用输入配对码，使用 Android content 命令通过 DocumentsProvider 查询目录和读取文件，强制停止后重复查询通过。尚未在 Windows Googlebook 实机验证应用选择器、写回和重新开机。0.3 测试签名不同，需先卸载。未替换 GitHub Latest。

## 0.25.0 正式发布
发布作业 50568219905 通过。已设为 Latest，发布后重新下载 ZIP、EXE 与 APK 校验通过。沿用上述体验包，包内 README 保留原标识。Windows Googlebook 实机写回待验证。

## 0.26.0 修复体验版
vmops.py、direct.go、workbench.js 和 rescue.ps1。95 项 Python 测试、Go race/vet、4 种 Chromium 尺寸、Linux QEMU 运行中增加转发及电源回退通过。Android 模拟器以非 root 连传两份同名中文文件，内容和索引均通过。Windows 实机会话仍待验证。上游跟踪提示新构建，暂保留已验证的 20261213。操作见 README.md。
发布检查点：使用 50570178235 的签名包，Android 50570178194 回读通过。
正式版 v0.26.0 发布任务 50570810838 成功，Latest 和下载回验均通过，ZIP SHA256 4c690c2969e8c26689e37bdf92f50be9f0b10f4ecd59bc53e4ef78395e38f064。
0.26.1：共享页轮询会替换安装表单，已保留同会话状态。新增非 root Android 首装和覆盖安装回归，待 CI 验证。
Windows 50571489734 及签名校验通过。Go race、vet、Python 96 项通过，Chromium 旧版刷新丢失状态，新版保留。Android 50571489716 初始化 adb root 连接关闭，增加有限重试。
0.26.1 最终构建 50571692796 签名通过。Android 15 50571692771 非 root 首装、覆盖安装、两次打开、重名文件回读通过。ZIP SHA256 1f840b00ee6d425f0c6a70c9de69eb386e801a6dd1d42865a651a87a2f7562fd
v0.26.1 发布作业 50572059843 成功。Latest 及 ZIP、EXE、APK、CMD 回下载校验通过。
0.26.2 测试版：QEMU 本地 HDA 设备创建成功，音频、摄像头默认不采集。客体兼容性待测。
0.26.2：Windows 50594919198 构建、自签名、下载哈希通过。Android 15 50594919175 首装、覆盖、校验打开、诊断和直传回读通过。99 项 Python 测试、Go race/vet、Chromium 预设和布局通过。未在 Windows 实测设备。
0.27.0：Guest Tools 0.5 使用独立包名和 provider，移除临时随机签名，构建与签名分离。
0.27.0：ACS 签名作业 50595752357，已验证正式证书指纹 aea1a8e0a9ea81585425e17cbc5c433a2eb334206e4f9a8cbdeefbd74d0e3c57。
0.27.0 已发布。Windows 50595935287，Android 50595935235，正式发布 50596238474 通过。99 项 Python、Go race/vet、Chromium UI、Android 非 root 共存升级、ZIP 及独立 APK 校验通过。Windows Googlebook 实机待测。
0.27.1 诊断测试版：用户 10 的 RX 9060 XT 已有 VirGL 输出，摄像头 0。终端 SIGABRT 和皇室战争需分别排查，原 AVF 检测无效。
0.28.0 第一阶段：Tools 0.6 新增前台限时音量测试、摄像头枚举和手动相机入口，保留 0.5 包名。
Tools 0.6 ACS 证书核对通过，验证 0.5 配对保留和前台麦克风测试。

0.28.0：ACS 签名 50600364830，Android 50600474939 验证配对保留、录音测试 143616 个采样、直传及升级。本地 102 项 Python 测试、Go race/vet、四种界面尺寸和模拟 USB 选择通过。WHPX 上游配置关闭 VMX/SVM，未强制打开。未宣称修复应用崩溃。
0.29.0：修复 RGB/IR 复合设备识别。按物理设备计数，新增 Windows 驱动和 UsbDk 状态、QEMU info usbhost/usb 分层监测及 Android USB 枚举。
0.29.1：QMP 按对象读取 USBDevice.attached，区分 false、查询错误、超时和过期，列表作补充。 Python 104 项、Go race、双平台 vet 和 Linux QEMU USB 模拟设备实测通过。Windows 真机待验。

0.30.0 测试 · 已接入两款应用的单独冷启动复测、退出记录筛选和 USB 超时重试。107 项 Python、Go race、Windows vet、QEMU 控制通道冒烟通过。尚未验证 Android 真机。
0.30.0 增补 · 可选 WHPX 嵌套虚拟化，按宿主厂商开启 VMX 或 SVM。108 项 Python、Go race 与 Windows vet 通过。未实测客体 KVM。
0.30.1 用户实测 SVM 与 KVM 节点可见，终端仍在 Wayland 初始化退出，游戏原生加载报 02。修复 brief 解析，增加按用户 UID 过滤启动日志。110 项 Python 通过。

2026-12-20 · 基于 caf9854，vmops.py 与 test_media.py 修复 ADB 超时误判、Android 本地时间退出记录漏报和 QMP 重试被迟到错误取消。python -m unittest test_media 17 项通过。未连接用户 Windows 主机或客体，未验证应用恢复与 USB 透传。下一步按 TASKS.md 的 P0 项实测，未发版。

2026-12-20 · 基于 b698c0b。gpu_builder.py、manager.py 修复已选择蓝牙时仍清空服务的问题，仅影响首次构建。vmops.py 补充系统蓝牙声明缺失提示及终端图形属性。test_gpu.py、test_media.py 等四个模块共 51 项通过，缺少 qemu-img / qemu-io 跳过 3 项，构建脚本 sh -n 通过。未构建完整镜像，未验证实机，未发布。现有镜像的服务恢复及两款应用闪退仍待处理。

2026-12-20 · 627d8f9 后续。repair_virgl.py、test_repair_virgl.py、VIRGL_REPAIR.md 已加入独立副本修复流程。QEMU 10.0.13，python -B -m unittest discover 共 60 项通过，无跳过。新测试使用小型真实 QCOW2 和模拟厂商构建，按客体可见内容分块核验。未运行完整镜像构建、Windows 及 Android 实机验收，未发版。后续按 TASKS.md 续跑。

2026-12-20 · 基于 a612b47。gpu_builder.py、manager.py、repair_virgl.py 增加可选 Pastel 副本，vmops.py 终端复测区分 Vulkan 枚举结果与配置声明。test_gpu.py、test_media.py 新增 6 项。python -B -m unittest discover 共 66 项通过，构建脚本 sh -n 通过。测试使用模拟厂商文件和真实 QCOW2 小盘，未构建完整 Android 镜像，未发布。实机步骤见 VIRGL_REPAIR.md。

2026-12-20 · 0.31.0 兼容性测试版。存储页接入蓝牙和 Pastel 副本，沿用目录冲突检查、实例锁及下载校验。129 项 Python 测试、Go race、Linux 和 Windows vet、Windows amd64 交叉构建、内嵌 Python 与 EXE 资源和更新包测试通过。首次 /tmp 不足已换至工作盘，补入原有 syso 后复测通过。Windows 实机及完整 Android 镜像待验收。

发布验收 · GitHub main 46e1f4260b04da9f94a0eced941931fe57137cb8，v0.31.0 预发布，Actions 50631742571 成功（含 Windows、签名自检与回下载校验）。线上 ZIP SHA256 4ce3af1b5c1179b23e839115a2ea6dfec7fdbd310231a2b963bcda0fd9764e65。独立 QEMU 上游任务 50631742628 发现 20261218 更新，未切换。后续需审核新版本及实机回归。

2026-12-20 · QEMU 11.2.0 Windows x64 20261218。核对上游安装包 SHA-512，保留旧目录。修复新版本首次创建副本前未准备 QEMU。131 项 Python、Go race、双平台 vet、Windows 交叉编译、更新包与嵌入脚本测试通过。原 v0.31.0 发布资产保持不变。

dbf5596 验收完成。Windows QEMU 检查 50633777058 和启动器构建 50633777105 全部成功。qemu-img 与 emulator 均为 11.2.0。已签名预览构建可从 Actions 下载，未替换 Release。实机 WHPX 与 Android 应用仍待确认。
2026-12-20 · v0.31.1 已预发布。提交 847624ab2c75a957bcd66c9a2b82fb9959c2e295，流水线 50634276726 全部通过，签名验证及发布后回下载校验成功。

2026-12-20 · v0.31.1 后续。修复休眠自测 QMP 中断无提示，保存最近结果到实例配置并加入诊断报告。134 项 Python、Go race、Windows 构建和更新检查通过。Linux QEMU 10.0.13 TCG 实测无 SDL 场景，正确报告显示后端不可用，无图形快照与恢复通过。实机 WHPX 原因待查。

## 2027-01-02 · 0.31.3 开发中

manager.py 在更新快照前检查所有现存用户盘的异常标记，日志列出需启动并正常关机的模式。保留占用检查、快照时二次保护及完整性校验。异常标记不会自动清除。

test_update_preflight.py 新增 5 项，旧代码失败 3 项，修改后全部通过。Python 全量 139 项，117 通过，22 跳过。模拟双盘更新，保留真实 ensure_qemu，模拟进程和快照，版本探测调用由 6 次降至 2 次。尚未验证 Windows 耗时、实际 QCOW2 操作及运行期性能。下一步见 TASKS.md。

## 2027-01-02 · 0.31.3 运行性能

- vmops.py 按会话记录串口文件大小、时间和文件编号。每秒检查，变化时读取末尾 128 KiB，静止时每 5 秒复查。Linux 热缓存下对同一静态文件模拟 3000 次采样和 panic_reason 检查，5 轮 CPU 时间中位数 200 ms → 32 ms，读取 375 → 75 MiB。仅代表此段工作量。
- 就绪时 ADB 探测由两次进程调用变为一次，错误时再查连接状态。保留关机和修复流程。QMP 预览首帧后按查看请求截图，保留超时退出。workbench.js 按子节点比较，避免序列化整段日志。
- Python 144 项全部通过（含真实 QEMU 磁盘工具，临时目录需大于 10 GiB）。Go 测试、Windows amd64 交叉编译、Node 语法及 tests/workbench_diff.cjs 通过。未验证实际 WebView2 和客体帧率。无正式发布。

## 2027-01-02 · 0.31.3 Windows x64 测试包

复用有效 VirGL 后端，新增主机余量配置、就绪计时、持续 CPU 高占用及软件渲染提示。日志尾部按文件大小定长读取，Linux BenchmarkLogTail 三轮每轮 300 次，分配 22 → 6 次，约 171296 → 98697 B/op。Python 145 项、Go 测试与 vet、Node 检查、Windows amd64 GUI 构建及 ZIP 校验通过。未签名，未发布 Release。Windows 自测、WebView2 及客体性能待验。

## 2027-01-02 · 0.31.4

更新在暂存组件并检查目录后才做快照，失败时不替换。文件摘要使用 Python 3.11+ file_digest；16 MiB + 17 字节测试文件 tracemalloc 峰值 8393758 → 267377 字节。按实例保留两个常规会话的数值统计，诊断包同步包含。Python 149 项、Go 测试与 vet、Node 语法及刷新逻辑、Windows x64 GUI 构建、SHA256 和 ZIP 校验通过。未签名、未发布 Release，未实测 Windows。

## 2027-01-02 · 0.32.0

按实例保留 10 次摘要。区分启动与恢复，旧版保留但跳过对比。诊断包和 CSV 增加统计。运行期按时间加权 CPU，记录高负载秒数和 I/O 峰值。ADB 电量和渲染探测在等待启动期间复用连接。历史参数支持填入与撤销，不改变图形模式。
Python 151 项、Go 测试和 vet、Node 语法及两个脚本通过。Windows GUI 与测试程序交叉编译通过，ZIP 和 SHA256 验证完成。未签名，未发布 Release。Windows 实机和 WebView2 仍待验证。

## 2027-01-02 · 0.33.0

新增 VirGL 分辨率上限，修正 540p 表单值。可选 VirtIO 系统盘 I/O 线程，记录是否启用。互传页新增前台应用兼容性和游戏图层帧时间。休眠命令分离响应编号，确认暂停后再清理快照。
Python 158 项、Go 全量与 vet、Node 检查通过。Linux QEMU 10.0.13 TCG 已通过默认盘与线程盘跨进程恢复、临时盘 4 MiB 写入重开核验、ADB 端口与电源回退。使用 QEMU_SHARE 指定固件目录，运行 tests/sleep_smoke.py（默认及 GBOS_TEST_IOTHREAD=1）、tests/io_thread_smoke.py、tests/adb_live_smoke.py。Windows amd64 主程序和测试程序交叉编译、ZIP 与 SHA256 校验通过。未签名，未发布 Release。无 Windows 和 Android 实机数据，不确认真实帧率及应用闪退修复。

## 2027-01-02 · 0.33.1

修正多个 SurfaceView 存在时对过期图层的选择。Python 159 项通过，Go 常规测试通过。新增独立磁盘线程和休眠集成测试到发布流程。发布确认以 GitHub Actions 和 Release 实际结果为准。

## 2027-01-02 · 0.33.2

保留原休眠文件格式，用与休眠键绑定的显示信息恢复新会话。应用复测检查当前用户、UID、PID 和进程名，区分动态链接证据及 Wayland 初始化失败。Python 161 项、Go 常规及竞态、vet、JS 检查、两组 QEMU TCG 跨进程恢复通过。未证明 Android 闪退消失。未创建新 Release。

## 2027-01-02 · 0.33.3

VirGL 新增仅 Vulkan（禁用蓝牙）副本，便于无蓝牙原盘单因素对照。游戏冷启动即使进程消失也会核查包架构和 APK 数量。Python 163 项、Go 竞态、vet、JS 与 QEMU 独立 I/O 测试通过。构建脚本组合使用模拟厂商分区验证，未在用户镜像验证。暂停实机排查，等待终端与游戏复测输出。下一步按终端 Vulkan 枚举区分驱动缺失与初始化失败，按游戏 ABI 和动态链接证据判断。无 Release。

## 2027-01-02 · 0.34.0
page.html、workbench.js 完成首页快捷入口、进程资源、配置面板导航与撤销、直传分组。ui_preview_test.go 生成模拟状态，tests/workspace_ui.py 覆盖 320 至 1080 像素交互，tests/live_layout.py 覆盖四种尺寸刷新。Go race、vet、Node、Chromium 和 Python 163 项通过。下一步在 Windows 实机检查缩放与保存，继续保留 0.33.3 的 Android 诊断待办。
补测 USB 自动填入后修正未保存判断与撤销显示，tests/media_ui.py、tests/tools_ui.py、窗口与刷新回归通过。

## 2027-01-02 · 正式发布 v0.34.0
基于 1b0e0b8，校验版本、签名包和 Guest Tools。发布任务回下载核对 SHA-256，结果见 GitHub Actions 的 publish-0340-stable。

## 2027-01-02 · 上游致谢
核对 manager.py 的 REPO、CORE、启动参数和上游 README，补充项目分工及第三方声明链接。v0.34.0 发布任务 53223459905 已通过，Latest 与三项附件已核验。
