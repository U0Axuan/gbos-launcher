# 2026-12-13
基于 3df6f4e。managed.go 调用内嵌 manager.py，page.html 保留旧版手动入口。
通过 Python 四项模拟测试、固定上游 ZIP 真实解压、Go 测试和 Windows amd64 交叉构建。
接下来在 Windows 实机验证安装、重启与用户盘保留，记录日志和下载耗时。未完成项见 TASKS.md。

## 0.3.0
基于 fae722e。runtime.go 负责便携 Python，task.go 与 manager.py 交换任务状态。修复 Chromium 表单 Origin 为 null 导致 403。Go race、vet、5 项 Python 测试、官方 Python 包解压及 Windows amd64 交叉编译通过。Chromium 用模拟主机和下载进度检查四页、保存以及暂停、继续、取消。真实 Windows 和大陆下载性能仍待验证。
