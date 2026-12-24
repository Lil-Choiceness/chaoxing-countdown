# 三创赛官网与匿名统计 · 部署与运营手册（Cloudflare Pages 版）

> **当前线上地址**：<https://chaoxing-countdown.pages.dev>  
> **公开仓库**：<https://github.com/Lil-Choiceness/chaoxing-countdown>  
> **当前状态**：官网、数据看板、隐私说明、下载/安装/活跃/访问统计、Windows v1.2.0、Android APK 0.2.0 均已上线；上线前的 KV 测试数据已清空，之后看板上的数字均来自真实使用（含团队自测；当前已有少量真实下载/安装记录）。

---

## 1. 架构（最终采用 Cloudflare）

| 层 | 实现 | 说明 |
|---|---|---|
| 静态站点 | **Cloudflare Pages**（`site/`） | 首页、看板、隐私页、截图、APK |
| 统计 API | **Cloudflare Pages Functions**（`functions/api/*.js`） | `/api/dl`、`/api/telemetry`、`/api/pageview`、`/api/exe`、`/api/stats`、`/api/health` |
| 数据存储 | **Cloudflare KV** `chaoxing-stats`，绑定变量名 `my_kv` | 事件键 + 25 秒聚合缓存 |
| Windows exe（42.7MB） | 存于 **GitHub 公开仓库**，由 `/api/exe` 流式代理 | Cloudflare Pages / EdgeOne 单文件上限 25MiB，exe 不能直接随站点上传；`/api/dl` 记完下载量后 302 到 `/api/exe`，由 Pages Function 从 GitHub raw 读取并转发，用户只访问 `pages.dev` |
| 源码/文档/证据 | GitHub 公开仓库 | 统计口径、测试、APK、exe、交接文档 |

**为什么不用 EdgeOne**：EdgeOne 免费版同样有 25MB 单文件限制，且中国大陆网络访问默认项目域名必须用 3 小时有效的预览链接（401），稳定访问要自定义域名 + ICP 备案；Cloudflare Pages 的 `*.pages.dev` 不需要域名/备案，KV 与函数可用 API/CLI 自动创建和绑定。EdgeOne 的历史脚本仍保留（见第 6 节），但不再作为主方案。

**关键实现文件**：

- `functions/api/_lib.js`：共享逻辑；同时兼容 EdgeOne KV（`{key}`/`complete`）与 Cloudflare KV（`{name}`/`list_complete`）；客户端 IP 优先 `CF-Connecting-IP`。
- `functions/api/exe.js`：GitHub raw 流式代理；上游地址由环境变量 `WIN_EXE_URL` 覆盖（当前固定到某个 commit，避免 GitHub raw 缓存旧 exe）。
- `scripts/build_cf_bundle.py`：组装 `cf/public`（静态，去掉 42.7MB exe）、`cf/functions`、`cf/wrangler.toml`。
- `functions/api/_lib.js::downloadTarget()`：`WIN_DOWNLOAD_URL` 环境变量覆盖下载目标；当前设为 `/api/exe`。

## 2. 线上核对（评委/自己都可直接看）

- 首页：<https://chaoxing-countdown.pages.dev/>
- 数据看板：<https://chaoxing-countdown.pages.dev/stats.html>
- 隐私说明：<https://chaoxing-countdown.pages.dev/privacy.html>
- 健康检查：<https://chaoxing-countdown.pages.dev/api/health>
  - 应看到 `"kv_bound": true`、`"custom_salt": true`、`"download_targets": {"win":"/api/exe", ...}`。
- 原始聚合 JSON：<https://chaoxing-countdown.pages.dev/api/stats?fresh=1>（可公开复核）
- 当前 Windows exe SHA256：`720A1D50AD0B39E76739E30670699D467CADF51C78B8C748802B8254D28D60FE`
- Android APK SHA256：`7ECAC727A0C1BA930241018F94FE2A6E822C09A5442E2FD5B71A159E15D03F01`

```powershell
# 验证 exe 代理与哈希（约 40–60 秒）
curl.exe -L -o "$env:TEMP\job-countdown.exe" https://chaoxing-countdown.pages.dev/api/exe
Get-FileHash "$env:TEMP\job-countdown.exe" -Algorithm SHA256
```

> 注意：Cloudflare 可能拦截 `Python-urllib` 默认 User-Agent（返回 403）；用浏览器、`curl` 或 `requests`（自定义 UA）访问 `/api/stats` 即可。这不是接口故障。

## 3. 日常更新发布流程（已按此完成上线）

**本地工具与凭证**（都在 `.gitignore`，不要提交）：

| 文件/目录 | 用途 |
|---|---|
| `.tools\cf-cli` | 本地 Wrangler 4.158.0 |
| `.tools\git` | 便携 Git |
| `.cf_token` | 项目专用 User API Token（`cfut_…`，Pages/KV/Workers Scripts 写权限） |
| `.cf_account` | Cloudflare Account ID |
| `.cf_salt` | `STATS_SALT` 统计盐（写入 `[vars]`；更换只影响之后事件的去重哈希） |
| `.cf_kv_id` | KV 命名空间 ID（`chaoxing-stats`） |
| `.cf_exe_url` | `/api/exe` 的 GitHub raw 上游（**固定到 commit**） |

> 如果换电脑或 `.cf_*` 丢失：在 Cloudflare 控制台重新建一个 Custom API Token（Account → Cloudflare Pages → Edit、Workers KV Storage → Edit、Workers Scripts → Edit、Account Settings → Read），把 Account ID 与 Token 写入 `.cf_account`/`.cf_token`。项目名 `chaoxing-countdown`；KV 命名空间 `chaoxing-stats`；绑定名 `my_kv`。

### 3.1 改代码 / 改站点后

```powershell
cd D:\chaoxing
& .\.venv\Scripts\python.exe -m unittest discover -s tests      # Python：197 项
& "C:\Users\19683\AppData\Local\Temp\node_portable\node-v22.11.0-win-x64\node.exe" --test growth\tools\test_analytics.mjs   # Node：10 项
```

站点静态文案/样式：直接改 `site/`；重建后部署即可（见 3.3）。

### 3.2 发新版 Windows exe

1. 改代码；确认 `assets/analytics.json` 的 `landing_url` 是 `https://chaoxing-countdown.pages.dev`（当前已是；不要改回 localhost）。
2. 重新打包：
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_single_exe.ps1
   ```
3. 复制并更新校验信息：
   - `dist\作业倒计时.exe` → `site\downloads\chaoxing-countdown-win64.exe`
   - 更新 `site\assets\config.js` 的 `windows.sha256`、`windows.size` 与 `site\downloads\SHA256SUMS.txt`
4. 提交并推送 GitHub（exe 必须进 GitHub，`/api/exe` 从 GitHub 读取）：
   ```powershell
   & ".tools\git\cmd\git.exe" add -A
   & ".tools\git\cmd\git.exe" commit -m "release: 作业倒计时 vX.Y.Z"
   & ".tools\git\cmd\git.exe" push origin main
   & ".tools\git\cmd\git.exe" rev-parse HEAD
   ```
5. **更新固定上游**（避免 GitHub raw 缓存旧 exe）：把上一步输出的完整 commit SHA 写入 `.cf_exe_url`：
   ```
   https://raw.githubusercontent.com/Lil-Choiceness/chaoxing-countdown/<完整commit>/site/downloads/chaoxing-countdown-win64.exe
   ```
   同时写入 `.cf_exe_ref` 便于记录。
6. 部署（见 3.3）。

### 3.3 重新部署 Cloudflare Pages

```powershell
cd D:\chaoxing
$salt = (Get-Content .cf_salt -Raw).Trim()
$kv   = (Get-Content .cf_kv_id -Raw).Trim()
& .\.venv\Scripts\python.exe scripts\build_cf_bundle.py --name chaoxing-countdown --kv-id $kv --salt $salt

cd cf
$nodeDir = "C:\Users\19683\AppData\Local\Temp\node_portable\node-v22.11.0-win-x64"
$env:PATH = "$nodeDir;D:\chaoxing\.tools\cf-cli\node_modules\.bin;$env:PATH"
$env:CLOUDFLARE_API_TOKEN = (Get-Content D:\chaoxing\.cf_token -Raw).Trim()
$env:CLOUDFLARE_ACCOUNT_ID = (Get-Content D:\chaoxing\.cf_account -Raw).Trim()
wrangler pages deploy --project-name chaoxing-countdown --branch main --commit-dirty=true
```

- `build_cf_bundle.py` 会自动读取 `.cf_exe_url` 写入 `WIN_EXE_URL`，并生成 `WIN_DOWNLOAD_URL=/api/exe`、KV 绑定 `my_kv`、`STATS_SALT`。
- 部署成功后访问 `https://chaoxing-countdown.pages.dev`；检查 `/api/health` 三项：`kv_bound:true`、`custom_salt:true`、`download_targets.win == "/api/exe"`。
- 如果修改了 `functions/api/exe.js` 的上游默认值，仍建议用 `.cf_exe_url` + `WIN_EXE_URL` 固定 commit。

### 3.4 验收清单

- [ ] `GET /` 200；`GET /stats.html`、`/privacy.html` 200
- [ ] `GET /api/health`：`kv_bound:true`、`custom_salt:true`、`download_targets.win=/api/exe`
- [ ] `GET /api/dl?platform=windows&ch=test` → `302 /api/exe`；`GET /api/dl?platform=android&ch=test` → `302 /downloads/chaoxing-countdown-android.apk`
- [ ] `/api/exe` 返回的 SHA256 与 `site/assets/config.js` 一致（当前 `4E9107CC…`）
- [ ] `/downloads/chaoxing-countdown-android.apk` SHA256 = `7ECAC727…`
- [ ] 首启 exe 弹出「匿名使用统计说明」；同意后 `/api/stats` 安装/活跃 +1；设置里可关闭；卸载/清数据可复现
- [ ] `/api/stats?fresh=1` 可公开访问，指标字段与口径正确

### 3.5 清空测试数据（上线前必做）

**不要把 `z_stats_cache` 之外的测试事件留到正式统计里**。用 KV 管理 Token 清理（`bulk` 的请求体是**JSON 数组**，不是 `{keys:[...]}`）：

```python
# 用 .cf_* 凭证执行；依赖 requests 与 Python 3.12 venv
import requests, pathlib
acct = pathlib.Path(r"D:\chaoxing\.cf_account").read_text().strip()
tok  = pathlib.Path(r"D:\chaoxing\.cf_token").read_text().strip()
ns   = pathlib.Path(r"D:\chaoxing\.cf_kv_id").read_text().strip()
h = {"Authorization": "Bearer " + tok}
base = f"https://api.cloudflare.com/client/v4/accounts/{acct}/storage/kv/namespaces/{ns}"
keys = [k["name"] for k in requests.get(base + "/keys", headers=h, params={"limit": 1000}, timeout=30).json()["result"]]
if keys:
    print(requests.delete(base + "/bulk", headers=h, json=keys, timeout=60).json())
```

清理后 `/api/stats?fresh=1` 应显示 0；**之后不要再用测试下载/安装去“验证”**，否则会重新计入（每次验证后清一次即可）。

### 3.6 渠道二维码

```powershell
& .\.venv\Scripts\python.exe growth\tools\make_qr.py --base https://chaoxing-countdown.pages.dev --out growth\qr
```

会把不同 `?ch=`（微信、QQ、班级群、朋友圈、校园群、海报等）的二维码生成到 `growth\qr\`（已 gitignore，按需打印/发群）。每个渠道的下载/访问/安装会出现在看板「渠道」表。

## 4. 数据口径、隐私与限额

- 口径：下载量（按日去重：IP+UA+平台+渠道）、下载请求数（参考）、安装量（匿名安装 ID 去重）、活跃（按天去重，7/30 日区间去重）、访问人数（IP+UA+渠道+日去重）、渠道、版本。
- 隐私：不保存原始 IP/UA/安装 ID；只存加盐 SHA-256 截断哈希；安装 ID 随机生成在本机 `data/telemetry.json`；首启说明、可关闭、演示模式/关闭后不发送；不涉及学习通账号/课程/作业等学习数据。详见 `/privacy.html`。
- 存储：Cloudflare KV `chaoxing-stats`（最终一致，约 60 秒内；聚合缓存 25 秒）。
- 免费版限额（部署时）：KV 1GB、写 1,000 次/天、读 100,000 次/天；Pages Functions 10 万请求/天；Pages 单文件 25MiB。当前设计每次下载约 2 次写、每次安装 1 次写、每日活跃每安装 1 次写、每会话访问 1 次写；校赛规模足够。若推广爆量接近写上限：升级 Workers Paid，或临时减少 `r_` 原始请求/访问写入（改 `functions/api/*.js`）。
- Cloudflare Pages 项目/子域：`chaoxing-countdown.pages.dev`；KV 命名空间：`chaoxing-stats`；绑定名：`my_kv`。

## 5. 排障

| 现象 | 处理 |
|---|---|
| `wrangler pages deploy` 401/权限错误 | 检查 `.cf_token` 是否 `cfut_` 且含 Pages/KV/Workers Scripts 写权限；`wrangler whoami`；Account ID 是否匹配 |
| `/api/stats` 503 `kv_not_bound` | KV 绑定丢失/变量名不是 `my_kv`；检查 `/api/health`；用含 KV id 的 `wrangler.toml` 重新部署 |
| `/api/exe` 返回 502 | `WIN_EXE_URL` 写错/固定 commit 不存在/网络异常；先用 `curl -I` 看；检查 `.cf_exe_url` 与 GitHub 文件 |
| `/api/exe` 下载到旧 exe | GitHub raw 缓存：更新 `.cf_exe_url` 到新 commit 并重新部署；不要依赖 main 分支即时生效 |
| `/api/stats` 在脚本里 403 | Cloudflare 拦截 Python-urllib 默认 UA；换 `requests`/`curl`/浏览器 |
| 需要清 KV | 见 3.5；bulk 请求体必须是 JSON 数组 |
| 修改盐值 | 只影响之后的事件哈希去重，不改变历史聚合；`custom_salt` 应为 true |
| 端口/本地预览 | `node growth\tools\mock_server.mjs --port 8787`；本地 mock 仍有旧 exe 路由，仅用于 UI/接口联调 |
| 401 / 链接过期 | 那是 EdgeOne 旧方案的问题；当前 Cloudflare 不存在 3 小时预览限制 |

## 6. EdgeOne 历史方案（已弃用，保留作备用）

- 代码兼容 EdgeOne Pages Functions + KV（`functions/`、`edgeone.json`、`scripts/build_deploy_bundle.py`），曾部署到腾讯云 EdgeOne Makers，验证过首页/统计/下载跳转。
- 放弃原因：① 单文件 25MiB 限制（exe 42.7MB 无法直传）；② 中国大陆网络访问默认项目域名需 3 小时预览链接（否则 401），稳定访问必须自定义域名 + ICP 备案；③ 自定义域名/备案/KV 审批流程对参赛周期不友好。
- 如果以后仍要用：`scripts/build_deploy_bundle.py` → `edgeone makers deploy deploy -n chaoxing-countdown-site -t <Token> -a overseas` + 控制台自定义域名；EdgeOne 项目与 Token 可全部删除/吊销，不影响当前 Cloudflare 线上服务。

## 7. 仍需项目团队补充的信息

- `site/assets/config.js`：`team`、`school`、slogan（当前为空，页面自动隐藏/留空）与联系方式（QQ 群/邮箱；默认 GitHub Issues）。
- 安卓源码：如需 Android 安装/活跃统计，按 `growth/android/INTEGRATION.md` 接入 `Telemetry.kt`，把上报地址改为 `https://chaoxing-countdown.pages.dev/api/telemetry`，重打 APK 后更新 `site/downloads/`、`config.js`、`SHA256SUMS.txt`；当前 Android 仅计下载量。
- 推广后的真实数据截图、项目书/PPT 数据页：见 `docs/三创赛数据统计与宣传方案.md`。
- 安全收尾：Cloudflare Global API Key 已在聊天中出现过，建议在控制台 **Roll** 一次；项目专用 `cfut_` Token 可在比赛结束后删除；EdgeOne 旧 Token 可吊销、旧项目可删除。
