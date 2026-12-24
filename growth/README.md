# 三创赛 · 下载量与使用统计系统（EdgeOne Pages + KV）

本目录是「下载量 / 安装量 / 独立用户 / 活跃 / 渠道来源」的完整落地方案：
**GitHub 公开仓库**（源码与证据链）+ **腾讯云 EdgeOne Pages**（官网落地页 + 下载计数 + 匿名统计接口 + 公开数据看板）+ **Windows / Android 客户端匿名上报**。

> 实测（2026-12-24，本机网络）：`github.com` 可访问；GitHub Pages、GitHub Release 资源、`workers.dev`、`vercel.app` 均超时；`gitee.com`、腾讯云、`edgeone.site` 可访问。因此落地页与统计接口放在 EdgeOne Pages，文件也由 EdgeOne 托管，不再依赖 GitHub Pages / Release 下载。

---

## 1. 目录结构

```
site/                         落地页 + 数据看板 + 隐私说明（静态，部署输出目录）
  index.html                  官网首页（下载、实时数据、功能、FAQ）
  stats.html                  公开数据看板（KPI、趋势、渠道、导出 CSV）
  privacy.html                隐私说明
  assets/config.js            站点配置（GitHub 地址、版本/大小/SHA256、渠道名）
  assets/site.css / site.js / stats.js
  assets/img/                 截图、图标
  downloads/                  下载文件（chaoxing-countdown-win64.exe / -android.apk / SHA256SUMS.txt）
  favicon.ico
functions/api/                EdgeOne Pages Functions（自动路由 /api/*）
  _lib.js                     共用：KV 绑定、哈希、日期、聚合
  dl.js                       GET /api/dl?platform=windows|android&ch=渠道 → 计数 + 302 下载
  telemetry.js                POST/GET /api/telemetry → install / active 匿名上报
  pageview.js                 GET /api/pageview?ch=渠道 → 落地页访问
  stats.js                    GET /api/stats[?fresh=1] → 公开聚合 JSON（缓存 25s）
  health.js                   GET /api/health → 部署自检
edgeone.json                  EdgeOne Pages 配置（输出目录 ./site）
assets/analytics.json         Windows 客户端内嵌配置（部署后填 landing_url；构建时打进 exe）
growth/                       本目录：文档 + Android 接入 + 本地预览/测试
  tools/mock_server.mjs       本地预览服务器（Node 22，无需安装依赖）
  tools/test_analytics.mjs    统计函数单元测试（node --test）
  tools/make_qr.py            渠道二维码生成（部署拿到域名后运行）
  android/Telemetry.kt        Android 端匿名统计接入代码
  android/INTEGRATION.md      Android 接入步骤
docs/三创赛数据统计与宣传方案.md   指标口径、四周执行计划、项目书/PPT 数据页模板
core/telemetry.py             Windows 客户端匿名统计（随机 ID / install / active）
ui/consent_dialog.py          首次启动的匿名统计说明弹窗
tests/test_telemetry.py       客户端统计单测（本地 HTTP 接收器）
scripts/build_single_exe.ps1  Windows 单文件 exe 构建（内嵌 assets/analytics.json）
```

## 2. 指标口径（写进项目书前先对齐）

| 指标 | 定义 | 服务端实现 | 备注 |
|---|---|---|---|
| **下载量（按日去重）** | 同一天内，同一 IP+UA+平台+渠道 的下载请求只计 1 次 | 下载时写 `d_<日期>_<平台>_<渠道>_<哈希>` | 主指标；校园网 NAT 可能合并（偏保守） |
| 下载请求数 | 下载接口被调用总次数（含重复点击） | 下载时写 `r_<日期>_<平台>_<渠道>_<随机>` | 参考指标；用于观察真实请求规模 |
| **安装量（独立安装）** | 首次启动/同意统计后，随机安装 ID 去重 | `i_<平台>_<安装ID哈希>`（value 存版本/渠道/时间） | 卸载重装/清数据会重复计；服务端只存哈希 |
| **今日活跃** | 当天启动过的独立安装数 | `a_<日期>_<平台>_<安装ID哈希>` | 每天最多一次；按天天然去重 |
| 7 日 / 30 日活跃 | 区间内出现过的独立安装数（去重） | 聚合 `a_` 键 | 用哈希去重，不存原始 ID |
| 落地页访问人数 | 同一天同一 IP+UA+渠道 的访问去重 | `v_<日期>_<渠道>_<哈希>` | 看转化率（下载/访问）用 |
| 渠道 | 落地页链接 `?ch=xxx`（如 `wechat_group`、`campus`、`poster`） | 下载/访问事件键中带上 | 不含个人信息；可自行增加渠道名（字母/数字/下划线） |

**不收集**：学习通账号密码、cookie、课程列表、作业内容、成绩、姓名、学号、手机号、位置、通讯录、剪贴板、设备广告标识。下载/访问只把 IP+UA 做当日加盐哈希用于去重，不保存原始 IP/UA；安装 ID 只保存加盐哈希。

> 数据是匿名、自报、可被刷的（所有公开统计都有这个局限）。我们的原则：不做刷量/买量；保留公开接口与源码供核验；异常流量在项目书中说明。

## 3. 本地预览与自测（不联网、不需要 EdgeOne 账号）

```powershell
# 可选：安装 Node 22（仅本地预览/测试需要；EdgeOne 云端构建不需要你本机装 Node）
# 已经准备好一份 portable Node 时可跳过；或从 https://npmmirror.com/mirrors/node/ 下载 zip 解压

# 1) 统计函数单元测试（8 项：去重、分页、缓存、校验、盐值……）
node --test growth\tools\test_analytics.mjs

# 2) 启动本地预览（模拟 EdgeOne Pages 静态托管 + Functions + KV，KV 存到 growth\.local_kv.json）
node growth\tools\mock_server.mjs --port 8787
# 浏览器打开 http://127.0.0.1:8787/
#          http://127.0.0.1:8787/stats.html
#          http://127.0.0.1:8787/api/health
# 下载链接：/api/dl?platform=windows&ch=test
# 测试安装上报（PowerShell 里 curl 引号易丢，推荐用 Python 或 Postman）：
#   curl.exe -X POST -H "Content-Type: application/json" --data-binary "@payload.json" http://127.0.0.1:8787/api/telemetry
#   payload.json：{"event":"install","id":"a1b2c3d4e5f60718293a4b5c6d7e8f90","platform":"windows","v":"1.2.0","ch":"wechat_group"}
# 清空本地测试数据：删除 growth\.local_kv.json 后重启 mock server

# 3) Python 客户端统计测试（10 项）
.\.venv\Scripts\python.exe -m unittest tests.test_telemetry -v

# 4) 全量 Python 测试（应 197 项全绿）
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

> 本地预览地址 `127.0.0.1:8787` 不能直接用于线上；线上必须部署到 EdgeOne Pages（或其它公网 HTTPS 服务）。

## 4. 正式部署（腾讯云 EdgeOne Pages）

> 目标：拿到一个**国内可访问的 HTTPS 域名**（形如 `https://xxxx.edgeone.site`），并让 `/api/*` 正常工作、KV 已绑定。
> 控制台按钮名称可能随版本更新，以实际界面为准；关键要求是：**仓库含 `/site` 与 `/functions`、输出目录 `./site`、KV 绑定变量名 `my_kv`**。

### 步骤 0：准备 GitHub 仓库（一次性）

1. 安装 Git for Windows（https://git-scm.com/download/win 或 GitHub Desktop）。
2. 在 GitHub 新建**公开仓库**，例如 `chaoxing-countdown`。
3. 把本项目推上去（注意 `.gitignore` 已排除 `.venv/`、`data/`、`dist/`、`build/`、缓存；**不要**提交 `data/`，里面有你的学习通 cookie）：
   ```powershell
   cd D:\chaoxing
   git init
   git add .
   git commit -m "作业倒计时 v1.2.0 + 三创赛官网与统计"
   git branch -M main
   git remote add origin https://github.com/<你的用户名>/chaoxing-countdown.git
   git push -u origin main
   ```
   > 若还没有 Git，也可以先用 GitHub 网页上传，但 42MB exe + 8MB APK 网页上传很慢，建议装 Git。
   > 本机已经准备好一份便携 Git（`.tools\git\cmd\git.exe`，不提交到仓库）；也可以直接运行一键脚本：
   > ```powershell
   > powershell -NoProfile -ExecutionPolicy Bypass -File scripts\push_github.ps1 -RepoUrl https://github.com/<你的用户名>/chaoxing-countdown.git
   > ```
   > 脚本会自动 add/commit 并把当前 `main` 推到你的仓库；首次推送会弹出 GitHub 登录/授权窗口。
4. 把 `site/assets/config.js` 里的 `YOUR_GITHUB` 换成你的 GitHub 用户名，`team` / `school` 填团队/学校信息（可稍后补）。

### 步骤 1：创建 EdgeOne Pages 项目

1. 打开 EdgeOne Pages 控制台（中国站：<https://console.cloud.tencent.com/edgeone/pages>；如跳转到新版的 EdgeOne Makers 控制台，流程类似：导入 Git 仓库）。
2. 用微信/QQ 登录腾讯云账号（按提示完成实名认证；学生个人账号即可）。
3. 创建项目 → **导入 Git 仓库** → 授权 GitHub → 选择第 0 步的仓库。
4. 构建配置：
   - 框架：选「其他 / 静态站点 / Other」（若没有自动识别为静态站点，以实际选项为准）；
   - 构建命令：留空（纯静态，无需构建）；
   - 输出目录：`./site`（仓库根 `edgeone.json` 已写 `outputDirectory: "./site"`，一般会自动带出）；
   - Node 版本：20.18.0（仅为 Functions 运行，不影响静态页）。
5. 点击部署，等待完成，记下默认访问域名（如 `https://abc123.edgeone.site`）。
6. 浏览器打开该域名：应看到官网首页；打开 `/api/health`：此时 `kv_bound` 应为 `false`（下一步绑定 KV）。

> 如果控制台没有「输出目录」选项：确认 `edgeone.json` 已被读取；或在项目设置里把输出目录设为 `site`。如果 Functions 没有生效：检查仓库根是否有 `functions/` 目录、访问 `/api/health` 是否返回 JSON。

### 步骤 2：开通/绑定 KV（统计存储）

1. 控制台 → **KV 存储**（或项目内「KV 存储」菜单）→ 按提示**申请/开通** KV 账户（旧版文档提示名额有限、可能需要等待审核；新版 Makers 控制台一般可直接创建命名空间）。
2. 创建命名空间，例如 `chaoxing_stats`。
3. 把命名空间绑定到刚才的项目；**变量名必须填 `my_kv`**（代码同时兼容 `env.my_kv` 与全局 `my_kv`；若你实在想用别的名字，可在函数代码里改 `getKV()`）。
4. （推荐）在项目「环境变量」里添加 `STATS_SALT` = 一串随机字符串（例如 32 位），用于哈希加盐；**上线前设好，之后不要更换**（更换会让后续去重哈希变化，但历史计数不丢）。
5. 重新部署（若控制台提示需要），访问 `/api/health` 应看到 `"kv_bound": true`；访问 `/api/stats?fresh=1` 应返回统计 JSON；打开 `/stats.html` 应显示看板（初始全是 0）。

> KV 未绑定/未开通时：落地页仍在，但下载计数不增加（`/api/dl` 仍会 302 让用户下载，不会影响使用）；`/api/stats` 返回 503 `{"error":"kv_not_bound"}`。请不要带着这个状态去宣传。

### 步骤 3：配置地址、重新构建客户端、上传下载文件

1. 编辑 `assets/analytics.json`（**Windows 客户端**内嵌配置，构建时打进 exe）：
   ```json
   {
     "landing_url": "https://你的域名.edgeone.site",
     "telemetry_url": "",
     "privacy_url": ""
   }
   ```
   `telemetry_url` 留空即可（客户端会自动用 `landing_url + /api/telemetry`；`privacy_url` 留空自动用 `/privacy.html`）。如果域名以后要换，重新构建 exe 即可。
2. 编辑 `site/assets/config.js`：把 `repoUrl` / `issuesUrl` 改成你的 GitHub 仓库；填写 `team` / `school`；更新 `windows.version/size/sha256` 与 `android.*`。
3. 重新构建 Windows 单文件 exe：
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_single_exe.ps1
   ```
   新 exe 在 `dist\作业倒计时.exe`；把 `dist\作业倒计时.exe` 复制为 `site\downloads\chaoxing-countdown-win64.exe`（**保持文件名不变**，链接 `/api/dl` 才能继续工作）。
4. 更新 `site/downloads/SHA256SUMS.txt` 与 `site/assets/config.js` 的 `windows.sha256`、`size`（可用 `Get-FileHash`/Python 计算）。
5. 把 `dist\作业倒计时.exe` 复制到你的 `D:\作业倒计时\作业倒计时.exe`（本机日常使用）并重启（可选）。
6. 提交并推送到 GitHub，EdgeOne 会自动重新部署；打开 `/api/dl?platform=windows&ch=test` 应 302 到 exe 并开始增加数据。
7. 自检（可选）：
   ```powershell
   .\dist\作业倒计时.exe --telemetry-check   # 看输出里 configured=true、endpoint=你的域名/api/telemetry
   ```
   也可以把 exe 复制到一个空目录运行：首次启动应弹出「匿名使用统计说明」；同意后查看 `/stats.html` 的安装量 +1。

### 步骤 4：Android（下载计数已有；安装/活跃需源码接入）

- 当前 `site/downloads/chaoxing-countdown-android.apk` 为 0.2.0；落地页会统计它的下载量（`platform=android`）。
- 要让 Android 端也计入「安装量 / 活跃」，请按 `growth/android/INTEGRATION.md` 把 `Telemetry.kt` 接进 Android 源码、重新打包；把新 APK 发我/替换 `site/downloads/chaoxing-countdown-android.apk`，并更新 `config.js` 与 `SHA256SUMS.txt`。
- 在接入之前，项目书中 Android 端只能写「下载量」；安装/活跃数据来自 Windows 端（口径如实标注）。

### 步骤 5：渠道二维码与推广

1. 生成渠道二维码（需要 Python 包 `qrcode[pil]`；首次 `pip install "qrcode[pil]"`）：
   ```powershell
   .\.venv\Scripts\python.exe growth\tools\make_qr.py --base https://你的域名.edgeone.site --out growth\qr
   ```
   会生成 `wechat_group.png`、`qq_group.png`、`campus.png`、`poster.png`、`class_group.png`、`moments.png`、`xiaohongshu.png`、`friend.png`、`direct.png` 等二维码和 `links.md`。
2. 每个渠道用对应二维码/链接（`?ch=channel`）分发；看板「渠道来源」会区分下载与访问。
3. 推广建议与四周执行计划见 `docs/三创赛数据统计与宣传方案.md`。

### 步骤 6：验收（上线后逐项打勾）

- [ ] 手机 4G/5G 与校园网都能打开官网（不是仅本机可访问）
- [ ] `/api/health` → `ok:true, kv_bound:true`
- [ ] 下载 Windows：/api/dl 302 到 exe；`/stats.html` 下载量 +1（同一浏览器当天刷新不重复）
- [ ] 下载 Android：下载量 Android +1
- [ ] Windows 安装：同意统计 → 安装量 +1；当天重启不再增加；次日启动活跃 +1（可用两台设备/第二天验证）
- [ ] 关闭统计：设置里关掉后不再发送（安装量/活跃不再变化）
- [ ] 落地页 `?ch=wechat_group` 打开：访问 +1；从该链接下载：渠道=微信群 +1
- [ ] 数据看板「刷新数据」、导出 CSV、原始 JSON 正常
- [ ] 干净浏览器/无痕窗口打开（不依赖登录）能看到最新数据
- [ ] 仓库公开可访问；README/隐私页/GitHub 链接正确
- [ ] 页面在手机（Android 浏览器）上排版正常

## 5. 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `/api/stats` 503 `kv_not_bound` | KV 没开通/没绑定/变量名不是 `my_kv` | 按步骤 2 绑定；确认 `/api/health` 里 `kv_bound:true` |
| 下载计数不增加，但能下载 | 同 IP+UA+平台+渠道当天已计过；或 KV 未绑定；或访问的是直接文件 URL 而不是 `/api/dl` | 换渠道/次日/换设备；确认链接走 `/api/dl`；检查 health |
| 打开 `/api/dl` 404 | 文件名不是 `chaoxing-countdown-win64.exe` / `-android.apk`，或文件没在 `site/downloads/` 且没推送 | 按步骤 3/4 放置并推送 |
| 页面能开但 `/api/*` 500 | Functions 未生效（目录/构建配置）；或 KV API 差异 | 看 EdgeOne 部署日志；确认 `functions/api/*.js` 在仓库根；检查 `/api/health` |
| 首启没有弹统计说明 | exe 里 `landing_url` 为空（构建前没填 `assets/analytics.json`）或 `telemetry_enabled=false`、或已是旧版 | 按步骤 3 重新构建；`--telemetry-check` 检查 `configured` |
| 同意后安装量不增加 | 客户端无法访问统计域名；或 KV 未绑定；或该设备此前已上报过安装 | 浏览器打开 `域名/api/health`；看 exe 是否为新版（`configured=true`）；换新安装 ID 测试 |
| EdgeOne 构建失败 | 仓库过大/构建配置/Node 版本 | 确认 `edgeone.json`；查看部署日志；必要时用「直接上传」上传 `site/`（但 Functions 仍需 Git 或 CLI 部署） |
| GitHub 推送 42MB exe 很慢/失败 | 网络；单文件 <100MB 限制 | 换网络/重试；GitHub 单文件 >100MB 会拒绝（届时可改用 EdgeOne 直接上传/对象存储） |
| `*.edgeone.site` 在某些网络打不开 | 默认域名/DNS/运营商 | 换网络测试；绑定自定义域名（需按 EdgeOne 要求，可能涉及备案）；或应急改用云服务器 |
| KV 申请一直没通过 | 旧版 Pages KV 名额限制 | 用新版 EdgeOne Makers 控制台（存储 → KV）开通；或先以「下载量」为主、安装量等 KV 可用后补；必要时我们改用云服务器方案 |
| 页面显示 `YOUR_GITHUB` | `config.js` 没改 | 编辑并推送 |

## 6. 成本、限额与合规

- EdgeOne Pages **免费版**（以官方当前套餐为准，2026-12 查询）：静态托管、全局 CDN、Edge/Cloud Functions、Blob 1GB、项目存储 5GB 等；校园项目量级足够；免费版适合个人/非商业/原型，校赛项目符合。
- GitHub 公开仓库免费；单文件 <100MB（本 exe 约 43MB、APK 约 8MB）。仓库建议只保留源码 + 必要截图 + 下载文件；不要把 `.venv`/`data`/`dist`/`build` 提交。
- 隐私/合规：见 `site/privacy.html`、`packaging/第三方说明与许可.txt`。首次启动弹一次同意；可关闭；不收集学习数据；不刷量。
- 数据保留：比赛期间保留；比赛结束后可按需清空 KV 命名空间或保留公开数据（如需清空，在 EdgeOne KV 控制台删除命名空间）。

## 7. 应急与备选方案

1. **EdgeOne 暂时不可用**：把 `site/` 与 `functions/` 迁到有公网 IP 的服务器：静态站用 Nginx/任意静态服务器；`functions/api/*.js` 适配为 Node HTTP 服务（`growth/tools/mock_server.mjs` 已演示如何用 Node 运行同一套函数与 KV 模拟，可作最小化参考；生产需加 HTTPS、持久化与备份）。
2. **KV 迟迟不能开通**：先上线静态官网 + 直接文件下载（不统计/靠平台计数），同时把「安装/活跃」数据留到 KV 可用后；项目书中如实说明统计口径和时间范围。**不要**编造安装量。
3. **GitHub 无法访问**：把仓库镜像到 Gitee；但落地页/统计仍在 EdgeOne；源码链接改用 Gitee 镜像。
4. **域名访问不稳定**：在 EdgeOne 控制台绑定自定义域名（自行评估备案/费用）；二维码/链接统一用新域名后，记得更新 `assets/analytics.json` 并重打 exe。

## 8. 需要团队补充的信息（我会帮你替换）

- GitHub 用户名 / 仓库地址（`site/assets/config.js`、README、隐私页链接）
- 团队/学校名称、项目 slogan（`config.js` 的 `team` / `school`）
- Android 源码（用于接入 `Telemetry.kt` 并重打 APK；只有 APK 时只能统计下载）
- EdgeOne 部署后的域名（我用它更新 `assets/analytics.json`、重新构建带统计地址的 exe、生成渠道二维码、更新 `config.js` 的 SHA256/大小）
- 反馈渠道（GitHub Issues 已默认；如需 QQ 群/邮箱可加）

## 8.1 备用方案：EdgeOne CLI + API Token 直传（GitHub 导入弹窗失败时）

GitHub 导入依赖 EdgeOne 控制台的 OAuth 弹窗（`edgeone.cloud.tencent.com/pages/git/auth` 回调页通过
`window.opener.postMessage` 通知父页面）；如果弹窗被拦截/被当成普通标签页打开，页面会停在 `Installed`，
此时改用 **EdgeOne Makers CLI 直传**，不经过 GitHub 导入弹窗：

```powershell
# 1) 组装直传目录（site 静态文件 + functions/ 统计函数 + package.json + 精简 edgeone.json）
.\.venv\Scripts\python.exe scripts\build_deploy_bundle.py

# 2) 用 API Token 部署（本机已有便携 Node 与 EdgeOne CLI：.tools\eo-cli，均不入库）
$nodeDir = "C:\Users\19683\AppData\Local\Temp\node_portable\node-v22.11.0-win-x64"
$env:PATH = "$nodeDir;D:\chaoxing\.tools\eo-cli\node_modules\.bin;$env:PATH"
edgeone.cmd makers deploy "D:\chaoxing\deploy" -n chaoxing-countdown -t <API Token> -a chinese-mainland --json
```

- **API Token 获取**：登录腾讯云控制台 → 打开 <https://console.cloud.tencent.com/edgeone/pages?tab=settings>
  （或 EdgeOne Makers 控制台 → API Token 标签）→ **Create API Token / 创建 API Token** → 填用途（如
  `chaoxing-deploy`）、选较短有效期 → 提交 → 复制 Token（只显示一次）。**Token 只用于本次部署，不要提交到仓库；
  用完可在控制台删除/吊销。**
- `-n`：项目名（不存在会自动创建；若提示重名换一个，如 `chaoxing-countdown-site`）。
- `-a chinese-mainland`：中国站账号/Token 用这个；如果 Token 来自国际站（edgeone.ai）用 `-a global`。
- 部署成功后会输出访问域名（形如 `https://xxxx.edgeone.site`）；把域名发我即可继续更新 `assets/analytics.json`、
  重打 exe 等（后续更新只需重新运行上面两条命令；若改了 `site/`/`functions/` 先重新执行步骤 1）。
- **KV 绑定仍需在控制台完成**：部署后到项目 → KV 存储 → 开通/创建命名空间（如 `chaoxing_stats`）→ 绑定项目，
  变量名填 `my_kv`。CLI 只负责上传静态文件与函数；绑定 KV 后访问 `域名/api/health` 应为 `kv_bound:true`。
- 直传项目的类型是「直接上传」，与 GitHub 导入项目互斥；后续如果想让 GitHub 推送自动部署，可在控制台重新用
  Git 导入方式建项目（或继续用 CLI 直传）。

## 9. 相关文件

- 客户端统计代码：`core/telemetry.py`、`ui/consent_dialog.py`、`tests/test_telemetry.py`
- 客户端配置：`assets/analytics.json`
- 数据口径与宣传执行：`docs/三创赛数据统计与宣传方案.md`
- 隐私说明：`site/privacy.html`
- 使用说明/许可：`packaging/使用说明.txt`、`packaging/第三方说明与许可.txt`
