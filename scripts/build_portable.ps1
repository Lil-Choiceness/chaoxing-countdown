# -*- coding: utf-8 -*-
# ============================================================================
#  一键构建可分发包（给朋友用的 exe）
#
#  产物：
#    dist\作业倒计时-v1.2.0-win64\        可直接运行的分发文件夹
#    dist\作业倒计时-v1.2.0-win64.zip     发给朋友/网盘用的压缩包
#
#  用法（在任意目录执行均可）：
#    powershell -NoProfile -ExecutionPolicy Bypass -File D:\chaoxing\scripts\build_portable.ps1
#    powershell ... -File ...\build_portable.ps1 -SkipBuild   # 只重新组装，不重新编译
#
#  说明：
#   - 用项目自带 .venv 里的 Python；开发机需要 pyinstaller（脚本会自动 pip 安装）
#   - 分发文件夹只含 exe 与说明文档，绝不包含 data\（登录态/缓存）与字体文件
#   - MiSans 字体版权归小米，安装包不含字体，由「安装MiSans字体.exe」从官方下载
# ============================================================================
param([switch]$SkipBuild, [string]$Version = "1.2.0")

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
$DistRoot = Join-Path $Root "dist"
$BuildDir = Join-Path $Root "build"
$ExeDir = Join-Path $DistRoot "build"
$OutName = "作业倒计时-v$Version-win64"
$OutDir = Join-Path $DistRoot $OutName
$ZipPath = Join-Path $DistRoot "$OutName.zip"
$IconPath = Join-Path $Root "assets\app.ico"

function Write-Step([string]$Text) {
    Write-Host ""
    Write-Host "==> $Text" -ForegroundColor Cyan
}

if (-not (Test-Path $Py)) {
    throw "找不到虚拟环境解释器：$Py（请确认项目目录完整）"
}
New-Item -ItemType Directory -Force -Path $DistRoot, $BuildDir, $ExeDir | Out-Null

# ---- 0) 确保 pyinstaller 可用 ----
$hasPyInstaller = $false
try {
    & $Py -c "import PyInstaller; print(PyInstaller.__version__)" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { $hasPyInstaller = $true }
} catch { }
if (-not $hasPyInstaller) {
    Write-Step "安装 PyInstaller（首次构建需要联网）"
    & $Py -m pip install --disable-pip-version-check --no-input -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 安装失败" }
}

$VersionFileApp = Join-Path $BuildDir "version_info_app.txt"
$VersionFileFont = Join-Path $BuildDir "version_info_font.txt"
foreach ($vf in @($VersionFileApp, $VersionFileFont)) {
    if (-not (Test-Path $vf)) { throw "缺少版本信息文件：$vf" }
}

if (-not $SkipBuild) {
    # ---- 1) 主程序 exe ----
    Write-Step "构建主程序 exe（作业倒计时.exe）"
    & $Py -m PyInstaller --noconfirm --clean --onefile --windowed `
        --name "作业倒计时" --icon $IconPath --version-file $VersionFileApp `
        --hidden-import vendor.xuexitong_client --hidden-import core.service `
        --hidden-import pystray --hidden-import pystray._win32 --hidden-import six `
        --add-data "$Root\assets;assets" `
        --distpath "$ExeDir" --workpath "$BuildDir\pyi_app" --specpath $BuildDir `
        app.py
    if ($LASTEXITCODE -ne 0) { throw "主程序打包失败" }

    # ---- 2) MiSans 字体安装器 exe ----
    Write-Step "构建 MiSans 字体安装器 exe（安装MiSans字体.exe）"
    & $Py -m PyInstaller --noconfirm --clean --onefile --console `
        --name "安装MiSans字体" --icon $IconPath --version-file $VersionFileFont `
        --paths (Join-Path $Root "scripts") --hidden-import install_misans `
        --distpath "$ExeDir" --workpath "$BuildDir\pyi_font" --specpath $BuildDir `
        (Join-Path $Root "scripts\misans_launcher.py")
    if ($LASTEXITCODE -ne 0) { throw "字体安装器打包失败" }
}

foreach ($exe in @("作业倒计时.exe", "安装MiSans字体.exe")) {
    if (-not (Test-Path (Join-Path $ExeDir $exe))) { throw "缺少构建产物：$ExeDir\$exe" }
}

# ---- 3) 组装分发文件夹（只含 exe + 文档，不含 data / 字体）----
Write-Step "组装分发文件夹 $OutName"
if (Test-Path $OutDir) { Remove-Item $OutDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
Copy-Item (Join-Path $ExeDir "作业倒计时.exe") $OutDir
Copy-Item (Join-Path $ExeDir "安装MiSans字体.exe") $OutDir

$Docs = @()
$PackagingDir = Join-Path $Root "packaging"
if (Test-Path $PackagingDir) {
    $Docs = Get-ChildItem $PackagingDir -File | Where-Object { $_.Extension -in ".txt", ".md" }
    foreach ($doc in $Docs) { Copy-Item $doc.FullName $OutDir }
}
if (-not ($Docs | Where-Object { $_.Name -like "使用说明*" })) {
    Write-Warning "packaging\ 下没有『使用说明.txt』，分发包将缺少使用说明（请补）"
}

# 安全校验：分发包里绝不能出现 data/ 或字体文件
$leaked = Get-ChildItem $OutDir -Recurse -Force | Where-Object {
    $_.Name -eq "data" -or $_.Extension -in ".ttf", ".otf", ".woff", ".woff2" -or
    $_.Name -in "session_cookies.json", "credentials.bin", "settings.json", "scan_cache.json", "profile.json"
}
if ($leaked) {
    $names = ($leaked | ForEach-Object { $_.FullName }) -join "; "
    throw "分发文件夹包含不应分发的文件：$names"
}

# ---- 4) 打 zip ----
Write-Step "压缩为 $ZipPath"
if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
Compress-Archive -Path (Join-Path $OutDir "*") -DestinationPath $ZipPath -CompressionLevel Optimal

# ---- 5) 汇总 ----
Write-Host ""
Write-Host "构建完成：" -ForegroundColor Green
Get-ChildItem $OutDir | ForEach-Object {
    "{0,-28} {1,10:N0} KB" -f $_.Name, ($_.Length / 1KB)
}
$zipInfo = Get-Item $ZipPath
"{0,-28} {1,10:N0} KB" -f $zipInfo.Name, ($zipInfo.Length / 1KB)
Write-Host ""
Write-Host "分发文件夹: $OutDir"
Write-Host "分发包 zip: $ZipPath"
Write-Host "提示：给朋友发 zip 即可；千万不要把本机 data\ 目录一起发出去（含登录态）。"
