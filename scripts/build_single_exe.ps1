# -*- coding: utf-8 -*-
# ============================================================
#  构建「单文件 exe」：作业倒计时.exe
#  - 内置 MiSans 字体（Regular/Medium/Demibold/Semibold），启动时进程私有注册，
#    朋友电脑无需安装字体（遵循 MiSans 许可，不单独分发字体文件）
#  - 内置 assets（应用图标）、内嵌使用说明/第三方许可（托盘菜单可打开）
#  - 产物就是一个 exe：dist\作业倒计时.exe，双击即可运行
#
#  用法：
#    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_single_exe.ps1
#    powershell ... -File scripts\build_single_exe.ps1 -SkipBuild   # 只校验/组装
# ============================================================
param([switch]$SkipBuild)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Py = Join-Path $Root ".venv\Scripts\python.exe"
$BuildDir = Join-Path $Root "build"
$DistDir = Join-Path $Root "dist"
$ExePath = Join-Path $DistDir "作业倒计时.exe"
$IconPath = Join-Path $Root "assets\app.ico"
$VersionFileApp = Join-Path $BuildDir "version_info_app.txt"
$StageFonts = Join-Path $BuildDir "fonts_stage"
$StageDocs = Join-Path $BuildDir "docs_stage"

function Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }

if (-not (Test-Path $Py)) { throw "找不到 venv Python：$Py（请先创建 .venv）" }
if (-not (Test-Path $IconPath)) { throw "缺少图标：$IconPath" }
if (-not (Test-Path $VersionFileApp)) { throw "缺少版本信息：$VersionFileApp" }

# ---- 1) 准备 MiSans 字体（优先项目 assets\fonts，否则取本机已安装的官方字体）----
$FontSrc = Join-Path $Root "assets\fonts"
if (-not (Test-Path $FontSrc)) {
    $FontSrc = Join-Path $env:LOCALAPPDATA "Microsoft\Windows\Fonts"
}
$RequiredFonts = @("MiSans-Regular.ttf", "MiSans-Medium.ttf",
                   "MiSans-Demibold.ttf", "MiSans-Semibold.ttf")
foreach ($font in $RequiredFonts) {
    if (-not (Test-Path (Join-Path $FontSrc $font))) {
        throw "缺少字体文件 $font（请先运行 安装MiSans字体.exe 或把官方 ttf 放进 assets\fonts）"
    }
}
if (Test-Path $StageFonts) { Remove-Item $StageFonts -Recurse -Force }
New-Item -ItemType Directory -Force -Path $StageFonts | Out-Null
foreach ($font in $RequiredFonts) {
    Copy-Item (Join-Path $FontSrc $font) (Join-Path $StageFonts $font) -Force
}
Step ("字体已准备：$($RequiredFonts.Count) 个（约 " +
      [math]::Round(((Get-ChildItem $StageFonts | Measure-Object Length -Sum).Sum)/1MB,1) + " MB）")

# ---- 2) 准备内嵌文档 ----
if (-not (Test-Path $StageDocs)) { New-Item -ItemType Directory -Force -Path $StageDocs | Out-Null }
foreach ($doc in @("使用说明.txt", "第三方说明与许可.txt")) {
    $src = Join-Path $Root "packaging\$doc"
    if (-not (Test-Path $src)) { throw "缺少打包文档：$src" }
    Copy-Item $src (Join-Path $StageDocs $doc) -Force
}
Step "内嵌文档已准备：使用说明.txt / 第三方说明与许可.txt"

# ---- 3) 构建单文件 exe ----
if (-not $SkipBuild) {
    if (-not (Test-Path $DistDir)) { New-Item -ItemType Directory -Force -Path $DistDir | Out-Null }

    try {
        & $Py -c "import PyInstaller" 2>$null | Out-Null
    } catch {
        Step "安装 PyInstaller（清华镜像）"
        & $Py -m pip install --disable-pip-version-check --no-input --timeout 30 --retries 2 -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller 安装失败" }
    }

    Step "构建单文件 exe（内置字体 + 图标 + 文档）"
    & $Py -m PyInstaller --noconfirm --clean --onefile --windowed `
        --name "作业倒计时" --icon $IconPath --version-file $VersionFileApp `
        --hidden-import vendor.xuexitong_client --hidden-import core.service `
        --hidden-import pystray --hidden-import pystray._win32 --hidden-import six `
        --hidden-import ui.consent_dialog --hidden-import ui.qr_dialog --hidden-import ui.settings_dialog --hidden-import ui.tray --hidden-import core.telemetry `
        --add-data "$Root\assets;assets" `
        --add-data "$StageFonts;assets\fonts" `
        --add-data "$StageDocs;assets\docs" `
        --distpath "$DistDir" --workpath (Join-Path $BuildDir "pyi_single") --specpath $BuildDir `
        (Join-Path $Root "app.py")
    if ($LASTEXITCODE -ne 0) { throw "构建单文件 exe 失败" }
}

if (-not (Test-Path $ExePath)) { throw "缺少构建产物：$ExePath" }
$size = (Get-Item $ExePath).Length

Write-Host ""
Write-Host "构建完成（单文件，双击即可运行）：" -ForegroundColor Green
Write-Host ("  {0}" -f $ExePath)
Write-Host ("  大小：{0:N0} 字节（{1} MB）" -f $size, [math]::Round($size/1MB,1))
Write-Host "  内置：MiSans 字体 4 字重 / 应用图标 / 使用说明 / 第三方许可"
Write-Host "  数据目录：默认 %LOCALAPPDATA%\ChaoxingCountdown\data；"
Write-Host "            若 exe 同级已有 data\ 或 portable.txt，则优先用便携目录。"
