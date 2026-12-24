#requires -Version 5.1
<#
.SYNOPSIS
  在桌面创建或删除「作业倒计时」快捷方式。

.DESCRIPTION
  快捷方式指向 wscript.exe，参数为项目内的 启动作业倒计时.vbs，
  图标使用 assets\app.ico，工作目录为项目根目录。
  双击快捷方式即无窗口启动 app.py。

.PARAMETER Remove
  删除桌面上的「作业倒计时.lnk」。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1
  powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1 -Remove
#>
[CmdletBinding()]
param(
    [switch]$Remove
)

$ErrorActionPreference = 'Stop'

# 项目根目录 = 本脚本所在 scripts\ 的父目录（默认 D:\chaoxing）
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VbsPath     = Join-Path $ProjectRoot '启动作业倒计时.vbs'
$IconPath    = Join-Path $ProjectRoot 'assets\app.ico'
$DesktopDir  = [Environment]::GetFolderPath('Desktop')
$ShortcutPath = Join-Path $DesktopDir '作业倒计时.lnk'
$ShortcutName = '作业倒计时'

if (-not (Test-Path -LiteralPath $DesktopDir)) {
    Write-Error "桌面目录不存在：$DesktopDir"
    exit 1
}

# ---------------------------------------------------------------- 删除
if ($Remove) {
    if (Test-Path -LiteralPath $ShortcutPath) {
        Remove-Item -LiteralPath $ShortcutPath -Force
        if (Test-Path -LiteralPath $ShortcutPath) {
            Write-Error "删除失败：$ShortcutPath"
            exit 1
        }
        Write-Host "[OK] 已删除桌面快捷方式：$ShortcutPath"
    }
    else {
        Write-Host "[INFO] 桌面没有可删除的快捷方式：$ShortcutPath"
    }
    exit 0
}

# ---------------------------------------------------------------- 前置检查
$missing = @()
if (-not (Test-Path -LiteralPath $VbsPath))  { $missing += $VbsPath }
if (-not (Test-Path -LiteralPath $IconPath)) { $missing += $IconPath }
if ($missing.Count -gt 0) {
    Write-Warning '以下文件缺失（快捷方式仍会创建，但双击可能失败）：'
    $missing | ForEach-Object { Write-Warning "  - $_" }
}

# wscript.exe 用系统绝对路径，避免相对路径解析问题
$wscript = Join-Path $env:SystemRoot 'System32\wscript.exe'
if (-not (Test-Path -LiteralPath $wscript)) { $wscript = 'wscript.exe' }

# ---------------------------------------------------------------- 创建
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($ShortcutPath)
$lnk.TargetPath       = $wscript
$lnk.Arguments        = '"' + $VbsPath + '"'
$lnk.WorkingDirectory = $ProjectRoot
$lnk.IconLocation     = $IconPath + ',0'
$lnk.Description      = '学习通未交作业截止时间桌面倒计时'
$lnk.WindowStyle      = 1
$lnk.Save()
[void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($lnk)
[void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($shell)

# ---------------------------------------------------------------- 校验并输出
if (-not (Test-Path -LiteralPath $ShortcutPath)) {
    Write-Error "快捷方式创建失败：$ShortcutPath"
    exit 1
}

$item = Get-Item -LiteralPath $ShortcutPath
$shell2 = New-Object -ComObject WScript.Shell
$verify = $shell2.CreateShortcut($ShortcutPath)
$target = $verify.TargetPath
$args_  = $verify.Arguments
$work   = $verify.WorkingDirectory
$icon   = $verify.IconLocation
[void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($verify)
[void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($shell2)

Write-Host "[OK] 桌面快捷方式已创建：$ShortcutPath"
Write-Host "     名称          : $ShortcutName"
Write-Host "     大小          : $($item.Length) 字节"
Write-Host "     TargetPath    : $target"
Write-Host "     Arguments     : $args_"
Write-Host "     WorkingDir    : $work"
Write-Host "     IconLocation  : $icon"
Write-Host "     VBS 存在      : $(Test-Path -LiteralPath $VbsPath)"
Write-Host "     图标存在      : $(Test-Path -LiteralPath $IconPath)"
Write-Host '提示：删除快捷方式可运行  make_shortcut.ps1 -Remove'
exit 0
