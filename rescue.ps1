$ErrorActionPreference = 'Stop'
function Find-GBOS {
    $machines = @(Get-CimInstance Win32_Process -Filter "Name='qemu-system-x86_64.exe'" | Where-Object {
        $_.ExecutablePath -match '\\qemu(-[0-9]+)?\\qemu-system-x86_64\.exe$' -and $_.CommandLine -match 'gbos-[0-9]+[\\/]serial\.log'
    })
    if ($machines.Count -ne 1) { throw '需要一台正在运行的 GBOS 虚拟机。未找到或存在多台，未修改任何连接。' }
    $vm = $machines[0]
    if ($vm.CommandLine -notmatch 'hostfwd=tcp:127\.0\.0\.1:([0-9]+)-:5555(?![0-9])') {
        throw '旧版当前没有 ADB 转发端口。请在虚拟机内正常关机，用新版启动后点「活动 → 本次启用 ADB」。'
    }
    $port = [int]$Matches[1]
    $listener = @(Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 -LocalPort $port -OwningProcess $vm.ProcessId -ErrorAction SilentlyContinue)
    if ($listener.Count -ne 1) { throw '未确认端口属于此虚拟机，已停止。' }
    return $vm
}
function Start-GBOSRepair {
    $vm = Find-GBOS
    $null = $vm.CommandLine -match 'hostfwd=tcp:127\.0\.0\.1:([0-9]+)-:5555'
    $serial = '127.0.0.1:' + $Matches[1]
    $root = Split-Path (Split-Path $vm.ExecutablePath)
    Write-Host "虚拟机 $root   PID $($vm.ProcessId)   ADB $serial"
    $file = Join-Path $root 'downloads\platform-tools_r37.0.1-win.zip'
    if (!(Test-Path -LiteralPath $file) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne '45f4d63113e895ebde0c90f194099a4676b6ac653bd28d54314a9e022bbc1a99') {
        throw '平台工具缓存缺失或校验失败。请在新版「活动」中修复。'
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $temp = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
    try {
        $zip = [IO.Compression.ZipFile]::OpenRead($file)
        try {
            foreach ($name in 'adb.exe','AdbWinApi.dll','AdbWinUsbApi.dll') {
                [IO.Compression.ZipFileExtensions]::ExtractToFile($zip.GetEntry('platform-tools/'+$name),(Join-Path $temp.FullName $name))
            }
        } finally { $zip.Dispose() }
        $adb = Join-Path $temp.FullName 'adb.exe'
        Write-Host '仅重连当前虚拟机。请先结束正在进行的文件传输。'
        if ((Read-Host '按回车开始，输入任意文字取消') -ne '') { return }
        if ((Find-GBOS).ProcessId -ne $vm.ProcessId) { throw '虚拟机已切换。' }
        & $adb disconnect $serial
        & $adb connect $serial
        for ($i=0; $i -lt 15; $i++) {
            $state = & $adb devices | Where-Object { $_.StartsWith($serial + [char]9) }
            if ($state -match '\sdevice$') { break }
            if ($i -eq 0) { Write-Host '请解锁 Android，在调试提示中点允许。' }
            Start-Sleep 2
        }
        if ($state -notmatch '\sdevice$' -or !$state) { throw "ADB 未连接。$state 请查看虚拟机的调试授权。" }
        Write-Host "ADB 已连接。手动连接命令 adb connect $serial"
        if ((Read-Host '已保存工作并需要正常关机时输入 S，直接回车保留运行') -eq 'S') {
            if ((Find-GBOS).ProcessId -ne $vm.ProcessId) { throw '虚拟机已切换。' }
            & $adb -s $serial shell svc power shutdown
            Write-Host '已尝试请求 Android 关机，请检查虚拟机窗口。未强制断电。'
        }
    } finally { Remove-Item -LiteralPath $temp.FullName -Recurse -Force -ErrorAction SilentlyContinue }
}
if ($env:GBOS_RESCUE_TEST -eq '1') { Write-Output 'rescue-ok'; exit 0 }
try { Start-GBOSRepair } catch { Write-Host $_.Exception.Message }
$null = Read-Host '按回车关闭'
