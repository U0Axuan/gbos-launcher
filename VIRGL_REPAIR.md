# 旧版 VirGL 蓝牙修复副本（实验性）

适用于由启动器管理、已有 VirGL 用户盘及配套 QEMU 的 Windows 安装。0.31.0 已集成到「存储与恢复 → VirGL 兼容性副本」。选择新的父目录并确认后创建，成功后在同页切换到该父目录。图形界面无需另装 Python。以下另列源码命令行用法。它在新目录重新构建厂商分区，保留原厂蓝牙服务配置。USB 驱动、适配器挂接与 Android HAL 仍需验证。默认不启用 Vulkan。可选的 --pastel 仅用于独立副本对照测试。

1. 正常关闭 Android 并退出启动器。不要使用休眠状态。确保原目录有独立备份，目标磁盘至少留出一份 VM 副本及构建临时空间。临时副本含用户数据，请使用受信任的本地磁盘。
2. 获取本分支完整源码，在源码目录打开 PowerShell，安装 Python 3.11 或更高版本。把第一个路径改成含 prepared 和 .version 的原 VM 目录，第二个改成尚不存在的同级目录。脚本需要联网下载并校验构建工具，可移除 --china 改用默认下载源。

```powershell
py -3.11 .\repair_virgl.py "D:\GBOS\VM" "D:\GBOS\VM-BT" --china
```

3. 等待副本校验完成。校验需顺序读取虚拟磁盘，容量大时耗时较长。仅在副本中启动 VirGL，检查应用数据，选择闲置的蓝牙适配器并重启，核实 QEMU 挂接、Android USB 编号、BLE 声明和实际配对。勿占用正在连接键鼠的蓝牙设备。
4. 若测试失败，正常关闭副本并切回原 VM。请勿混用两套磁盘。原 VirGL 快照仅在原目录使用，副本不会继承这些快照。未通过校验时不会发布目标目录。

已用小型 QCOW2 测试分层读取、厂商分区替换和异常中止。真实镜像重建、Windows 启动及外设配对尚未验收。

## Linux 终端闪退的对照测试

在同一原 VM 上分别制作默认副本和实验副本，使用不同的空目标路径。实验副本同时保留蓝牙服务和原厂 64 位 SwiftShader 软件 Vulkan 驱动，EGL 继续使用 Mesa，ANGLE 与 HWUI Vulkan 保持关闭。实际 OpenGL 加速情况需核对 GLES 输出。原厂驱动缺失、镜像空间不足或构建确认缺失时停止，不发布副本。

```powershell
py -3.11 .\repair_virgl.py "D:\GBOS\VM" "D:\GBOS\VM-Pastel" --china --pastel
```

每次只启动一个副本，保持 CPU、显卡、USB 设置相同。授权 ADB 后，用下列命令检查当前客体。如有多个设备，请在 adb 后添加 -s 和目标序列号。

```powershell
adb shell getprop ro.hardware.egl
adb shell getprop ro.hardware.vulkan
adb shell cmd gpu vkjson | Select-String 'deviceName'
adb shell dumpsys SurfaceFlinger | Select-String 'GLES:'
```

实验副本应显示 mesa、pastel，并枚举出 SwiftShader。命令不可用时记为未知。设备枚举不保证 Wayland 渲染器可用。分别冷启动 Linux 终端和皇室战争，记录能否进入可执行命令的 Linux shell、能否进入游戏主界面。若仍闪退，保留本次启动日志和退出原因。出现异常时关闭副本，切回原目录。

### 0.33.3 单独启用 Vulkan

标准 VirGL 镜像禁用蓝牙时，使用「仅 Vulkan（禁用蓝牙）」即可在独立副本保留 SwiftShader 和 Mesa EGL，同时保持蓝牙服务禁用。需要保留蓝牙服务时仍使用「创建蓝牙 + Vulkan 副本」。新选项仅在启动器内提供。使用前后均需在同一 Android 用户下复测，比较 Vulkan 枚举及本次退出原因。
