# -*- coding: utf-8 -*-
# 一键把本项目推送到你的 GitHub 公开仓库（首次推送会弹出 GitHub 登录/授权）。
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\push_github.ps1 -RepoUrl https://github.com/<你的用户名>/chaoxing-countdown.git
# 说明：
#   - 优先使用 .tools\git 下的便携 Git（本机已准备），没有则用系统 git；
#   - 会自动 add/commit 未提交的改动，再 push 到 origin/main；
#   - 你的 GitHub 仓库需要先在网页上创建（空仓库即可），不要勾选 README/.gitignore。
param(
    [Parameter(Mandatory = $true)][string]$RepoUrl,
    [string]$Message = "chore: update site config / stats"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root
$git = Join-Path $Root ".tools\git\cmd\git.exe"
if (-not (Test-Path $git)) { $git = "git" }
try {
    $null = & $git remote get-url origin 2>$null
    if ($LASTEXITCODE -eq 0) { & $git remote set-url origin $RepoUrl }
    else { & $git remote add origin $RepoUrl }
} catch { & $git remote add origin $RepoUrl }
& $git config credential.helper manager
& $git add -A
$pending = (& $git status --porcelain | Measure-Object).Count
if ($pending -gt 0) {
    & $git commit -m $Message | Out-Host
}
& $git push -u origin main
if ($LASTEXITCODE -ne 0) {
    Write-Host "推送失败：请确认仓库已创建、网络正常，并在弹出的窗口里登录 GitHub。" -ForegroundColor Yellow
    exit 1
}
Write-Host "已推送到 $RepoUrl" -ForegroundColor Green
