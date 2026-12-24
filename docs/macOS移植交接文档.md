# 作业倒计时 · macOS 移植交接文档

> 版本：v1.0（交接文档）
> 日期：2026-11-09
> 交接对象：负责把「作业倒计时」移植到 macOS 的开发者
> 当前基线：Windows 版 **v1.1.0**（单文件 exe，已在 Windows 11 上交付并验收）
> 源码位置：`D:\chaoxing`（Windows 开发机，当前**没有 git 仓库**，见 §9.1）

---

## 0. 一分钟摘要

这个项目是一个 **学习通（Chaoxing）未交作业截止倒计时桌面小组件**：读取你已加入课程里的作业列表，把「最近截止」和多个 DDL 用倒计时展示；支持扫码/密码登录、壁纸毛玻璃、桌面最低层、迷你模式、系统托盘、单实例、内置 MiSans 字体、单文件 exe 分发。

Windows 版已经打磨完成。移植到 macOS 的核心工作分三块：

1. **可以直接复用（90% 左右）**：`core/` 业务层、`vendor/` 学习通只读客户端、`tests/` 中与网络/解析/二维码相关的测试；
2. **必须重写的是平台适配层**：窗口层级（永远在桌面层）、毛玻璃、托盘/菜单栏、单实例、开机自启、DPAPI→Keychain、屏幕截图；
3. **打包分发方式发生变化**：macOS 双击运行的载体是 `.app` bundle（可用 zip/dmg 发送），需要 codesign + notarization 才能让别人的 Mac 顺利打开。

推荐路线：**保留 Python 核心，UI 用 PySide6 重写，并用 PyObjC（`pyobjc-framework-Cocoa` / `pyobjc-framework-Quartz`）补齐 NSWindow 层级、NSVisualEffectView 毛玻璃、NSStatusItem 菜单栏图标**。如果希望改动量最小，也可以用 Tkinter + PyObjC 快速移植，但透明圆角窗口的风险明显更高（详见 §3.2 与 §8）。

---

## 目录

1. 项目背景与目标
2. 当前 Windows 版技术现状
3. macOS 目标架构与选型（推荐路线/能力映射）
4. 逐项移植设计（桌面层/毛玻璃/字体/托盘/单实例/打包/权限…）
5. 模块级改造清单
6. 分阶段实施计划（P0-P4）
7. 测试与验收（含手工验收清单）
8. 风险与坑
9. 交接环境与物料
10. 附录（代码骨架/API 速查/schema/术语/参考）
11. 交接确认清单

---

## 1. 项目背景与目标

### 1.1 需求演进（用户原话口径）

| 阶段 | 用户需求 | 最终落地 |
|---|---|---|
| 1 | 读取学习通已加入课程的作业，做桌面倒计时 | Python + 学习通只读客户端，扫码/密码登录，扫描作业，桌面悬浮窗倒计时 |
| 2 | 做成桌面小组件、字体改 MiSans、毛玻璃、像 macOS 的视觉效果 | 单窗 Canvas 绘制 + 壁纸模糊玻璃卡片，MiSans 字体，圆角/阴影/悬停工具条 |
| 3 | 永远在最低图层；贴边时不能显示不全；多个 DDL 能用鼠标滚轮滚动 | Win32 强制窗口置底 + 工作区钳制 + 独立滚动 Canvas（平滑像素滚动） |
| 4 | 左上角高亮锯齿修掉，并打包发给朋友 | 根因是 Wallpaper Engine 动态壁纸与系统壁纸文件不一致；改为抓真实桌面画面 + 4× 超采样描边；PyInstaller 打包 |
| 5 | 扫码登录不能用；没有折叠到托盘 | 扫码按钮漏注册点击事件（修复）；新增系统托盘、托盘菜单、单实例、登录态失效自动弹设置 |
| 6 | 把字体嵌进去，做成一个可以直接双击运行的 exe | 单文件 exe：内置 MiSans 四字重（进程私有注册）、图标、说明/许可文档；数据默认 `%LOCALAPPDATA%`，支持便携覆盖 |
| 7（本次） | **在 MacBook 上实现全部功能** | 本文档 |

### 1.2 功能清单（macOS 验收目标）

| # | 功能 | 行为描述 | macOS 验收标准 |
|---|---|---|---|
| F1 | 登录 | 学习通账号密码登录 / 学习通 App 扫码登录（二维码、刷新、手机确认） | 两种方式都能登录；登出可清除；登录态持久化（Keychain/本地） |
| F2 | 扫描作业 | 读取已加入课程（≤40 门）、每门课程作业（≤80 条详情），过滤已完成/已提交，按截止时间排序 | 登录后能拉到与网页端一致的未交作业；失败课程有错误提示；有缓存 |
| F3 | 倒计时展示 | 最近截止大号倒计时 + 列表；已截止/6h/24h/3天/更远不同颜色；无截止时间单独处理 | 每秒刷新；跨截止时间自动重排；时间使用北京时间 |
| F4 | 多 DDL 滚动 | 鼠标滚轮/触控板滑动列表，平滑滚动，右侧指示条 | 触控板双指滚动、鼠标滚轮均可用；不出现内容被截断 |
| F5 | 桌面小组件形态 | 无边框圆角卡片、macOS 风格毛玻璃、悬浮工具条 | 视觉接近 macOS 原生小组件；不是普通矩形窗口 |
| F6 | 永远最低图层 | 窗口在所有普通应用后面、壁纸之上；被应用遮挡是正常行为 | 打开浏览器等窗口会遮住小组件；退回桌面能看到；不被 Dock/菜单栏遮挡 |
| F7 | 完整显示 | 拖到屏幕边缘、换分辨率/多显示器时窗口完整可见、不越界 | 任何位置都完整可见；重启后恢复上次位置 |
| F8 | 迷你模式 | 折叠成 380×96 的小条，显示最近 DDL | 可切换、可恢复、位置正常 |
| F9 | 系统托盘/菜单栏 | 折叠到托盘；托盘图标菜单：显示/隐藏、立即刷新、打开设置、使用说明、关于与许可、退出 | 菜单栏图标存在且稳定；折叠/恢复可靠；菜单行为与 Windows 一致 |
| F10 | 单实例 | 重复双击不打开第二个，唤起已有窗口/设置 | 二次启动退出码 0，已有实例响应 |
| F11 | 开机自启 | 设置里开关自启 | 重启 Mac 后自动运行；关闭后 LaunchAgent/SMAppService 项被移除 |
| F12 | 设置 | 刷新间隔、窗口层级（桌面层/置顶）、字体效果开关、开机自启、演示模式、忽略范围 | 设置持久化并可即时生效 |
| F13 | 字体 | MiSans，无字体文件也能用（内置）；缺失时回退系统字体 | 干净 Mac 上界面为 MiSans；内置字体许可随程序 |
| F14 | 登录引导 | 未登录自动弹设置窗（置顶），引导扫码/密码登录 | 首次启动/登录失效时能看到登录引导 |
| F15 | 打包分发 | 一个可双击的产物；朋友无需安装 Python/字体 | `.app`（zip/dmg 发送）在干净 Mac 上能打开；Gatekeeper 处理说明 |
| F16 | 隐私/只读 | 不提交作业、不修改学习通；本地存储登录信息 | 抓包无写操作；data 目录/Keychain 说明清晰 |
| F17 | 自检/诊断 | 打包自检、扫码日志、错误提示 | 有等价的 `--font-check`、`--tray-check`、截图自检、`qr_debug.log` |

### 1.3 非目标

- 不自动完成/提交作业、不模拟学习通 App 的其他功能、不绕过学习通风控（9010 验证码）；
- 不做后台云同步、多账号切换（当前单账号）；
- 不追求与 Windows 版像素级一致，**优先 macOS 原生观感**（这一点需和产品 owner 确认，见 §4.14）。

---

## 2. 当前 Windows 版技术现状

### 2.1 技术栈与运行方式

- Python 3.12 + **Tkinter**（Canvas 自绘 UI，不用 ttk 主题）
- Pillow（毛玻璃合成、圆角遮罩、图标处理）
- requests + pycryptodome（学习通接口与 AES 密码加密）
- pystray + six（系统托盘，Windows 用 ctypes 后端）
- PyInstaller 6.x（onefile/windowed，单文件 exe）
- Win32 API（ctypes）：`SetWindowPos(HWND_BOTTOM)`、WndProc 子类化、`SPI_GETWORKAREA`、`PrintWindow`、`CreateMutexW`、DPAPI
- 测试：stdlib `unittest`，当前 **187 个测试全绿**

启动方式（Windows 本机）：

```powershell
# 源码开发
D:\chaoxing\.venv\Scripts\pythonw.exe D:\chaoxing\app.py
# 演示模式（假数据，不联网）
D:\chaoxing\.venv\Scripts\python.exe app.py --demo
# 截图自检（开发/验收用）
python app.py --demo --screenshot shots/ui_demo.png
python app.py --demo --screenshot-settings shots/ui_settings.png
python app.py --demo --screenshot-qr shots/ui_qr.png
```

### 2.2 代码地图（重要文件与职责）

| 文件 | 行数/大小 | 职责 | macOS 动作 |
|---|---|---|---|
| `app.py` | ~520 行 | 入口、argparse、DPI 感知、单实例互斥、托盘自检、截图流水线、冻结路径 | 重写平台初始化部分，保留参数/流程 |
| `core/models.py` | 10 KB | 数据契约（Assignment/ScanResult/QrCode…）、`DEFAULT_SETTINGS`、时间/uid 工具 | **直接复用** |
| `core/service.py` | 32 KB | `ChaoxingController`：登录、扫码、扫描、缓存、设置、登出 | **复用**，替换 `_sync_autostart`/路径细节；QR 逻辑原样 |
| `core/qrlogin.py` | 16 KB | 扫码 HTTP 会话与状态解析（passport2.chaoxing.com） | **直接复用** |
| `core/cache.py` | 8 KB | 扫描结果/个人资料 JSON 缓存（schema_version=1，原子写） | **直接复用** |
| `core/credentials.py` | 6 KB | 账号密码 DPAPI 加密存储 | **重写为 Keychain** |
| `core/settings.py` | 7 KB | 设置读写、数据目录、开机自启（HKCU Run） | **重写路径/自启** |
| `core/qrlog.py` | 1.4 KB | 扫码诊断日志（不记密码/cookie） | 直接复用 |
| `core/mock.py` | 7 KB | 演示模式假数据（10 条） | 直接复用 |
| `vendor/xuexitong_client.py` | 51 KB | 学习通只读客户端（登录/课程/作业/详情/教务等） | **直接复用**（纯 requests） |
| `ui/widget.py` | 82 KB | 主窗：层、拖拽、滚动、迷你、悬停工具条、菜单、托盘接入 | **重写/大改** |
| `ui/glass.py` | 37 KB | 毛玻璃引擎：壁纸来源、模糊、圆角/描边遮罩、动态壁纸探测 | 保留 blur/mask 算法，重写壁纸来源 |
| `ui/backdrop.py` | 11 KB | 玻璃适配层（截图模式/无玻璃回退） | 适配 |
| `ui/glassui.py` | 25 KB | Canvas 组件库（玻璃按钮/输入框/分段控件/开关/滑块） | 可复用/按新 UI 重写 |
| `ui/theme.py` | 9 KB | 颜色、字号、DPI 缩放、淡入 | 适配 Retina/系统外观 |
| `ui/fonts.py` | 11 KB | MiSans 检测、字重映射、FixedText 等宽数字 | 适配内置字体注册 |
| `ui/deskwin.py` | 10 KB | Win32 置底/工作区/钳制 | **删除，macOS 重写** |
| `ui/tray.py` | 6 KB | 托盘图标/菜单、文档入口 | 适配（pystray macOS 或 NSStatusItem） |
| `ui/settings_dialog.py` | 22 KB | 设置窗（登录、外观、刷新、其他） | 可复用（Tk）/重写（Qt） |
| `ui/qr_dialog.py` | 23 KB | 扫码登录窗（二维码/倒计时/刷新/取消） | 可复用/重写 |
| `tests/` | 187 tests | 解析、扫码、服务、字体玻璃、Win32、打包、e2e | 分类复用（见 §7） |
| `scripts/build_single_exe.ps1` | 4.9 KB | Windows 单文件 exe 打包 | **重写为 macOS .app 打包** |
| `scripts/build_portable.ps1` | 5.9 KB | 历史 zip/双 exe 打包 | 可废弃 |
| `scripts/accept_portable.py` | 21 KB | Windows 单 exe 独立验收 | **重写为 macOS 验收** |
| `docs/ARCHITECTURE.md` | 23 KB | Windows 架构与阶段决策记录 | 先读这份，再读本文 |
| `packaging/使用说明.txt` / `第三方说明与许可.txt` | 7.8/6.2 KB | 面向朋友的使用说明/许可 | 改写为 macOS 版 |
| `shots/` | 若干 PNG | UI/真实数据/托盘按钮截图 | 可作视觉参考 |

> 完整 Windows 架构与每阶段"为什么这么设计"（acrylic vs 壁纸模糊、HWND_BOTTOM vs WorkerW、动态壁纸的坑等）在 **`docs/ARCHITECTURE.md`**，强烈建议先读。

### 2.3 数据与文件（Windows 版）

| 路径 | 内容 | 敏感性 |
|---|---|---|
| `data/settings.json` | 设置（刷新间隔、层级、位置、迷你、自启、演示、范围、玻璃开关） | 低 |
| `data/session_cookies.json` | 学习通 cookie `{name: value}` | **高（登录态）** |
| `data/profile.json` | 姓名/学校缓存 | 中 |
| `data/scan_cache.json` | 扫描结果缓存（schema_version=1） | 中 |
| `data/credentials.bin` | DPAPI 加密的账号密码 | **高** |
| `data/qr_debug.log` | 扫码阶段诊断日志（不含密码/cookie） | 低 |
| `data/font_check.txt` / `tray_check.txt` | 打包自检输出 | 低 |

单 exe 版数据目录规则（Windows）：

- 默认：`%LOCALAPPDATA%\ChaoxingCountdown\data`
- 便携覆盖：exe 同级存在 `data\` 目录或 `portable.txt` 时用同级 `data\`
- 账号密码：DPAPI，仅当前 Windows 用户可解密；**macOS 对应 Keychain**

### 2.4 关键流程

1. **启动**：DPI 感知 → 注册内置字体（单 exe）→ Tk → 字体检测 → 清理/获取单实例 → 加载缓存 → 有缓存先显示，随后自动扫描；未登录/缓存失效则 800ms 后弹设置窗引导登录。
2. **密码登录**：`vendor` client 用 AES-128-CBC 加密密码，POST passport2 登录页 → 校验 i.chaoxing.com 登录标记 → 保存 cookie（或 DPAPI 凭据）→ 拉 profile → 扫描。
3. **扫码登录**：拉登录页取 uuid/enc → `GET /createqr` 取二维码 PNG → 每 2s `POST /getauthstatus/v2`（WAITING/SCANNED/CONFIRMED/EXPIRED/ERROR）→ 确认后 `finalize()`（GET i.chaoxing.com）→ 保存 cookie → 探测登录态（重试 3 次 + 拉课程兜底）→ 刷新界面。
4. **扫描**：`scan()` 后台线程 → 课程列表（≤40）→ 每门课作业列表 → 取未完成作业详情（≤80）→ 生成 `Assignment` → 排序/缓存/UI 回调。课程间 sleep 0.8s、详情 0.3s，异常课程写入 `errors`。
5. **桌面层**：Win32 子类化 WndProc 强制 `HWND_BOTTOM`，2s 兜底沉底；`SPI_GETWORKAREA` 钳制；`WS_EX_TOOLWINDOW` 不出现在 Alt+Tab。
6. **托盘/单实例**：pystray 图标 + 菜单；命名互斥量 `Local\ChaoxingCountdownWidget_v1`；第二个实例写 `data/show.request` 后退出，运行实例 tick 消费并显示/打开设置。
7. **打包**：PyInstaller onefile windowed，assets/fonts/docs 通过 `--add-data` 内嵌；`--font-check`、`--tray-check` 自检；`scripts/accept_portable.py` 独立验收。

### 2.5 关键设计决策（移植时不要踩回头路）

1. **毛玻璃不用 Windows Acrylic**：Acrylic 无法做 24px 自定义圆角和"壁纸跟随"效果；改为 Pillow 壁纸模糊 + 圆角遮罩。macOS 上同理，优先 `NSVisualEffectView`（原生 behind-window 模糊），而不是自己截图模糊。
2. **桌面层不用 WorkerW reparent**：Tk 窗口 reparent 到 WorkerW 后失去鼠标/滚轮输入，放弃；改为强制置底 + 定时沉底。macOS 上用 NSWindow level + collectionBehavior。
3. **动态壁纸坑**：Windows 的 SPI/COM 壁纸文件与 Wallpaper Engine 实际动态壁纸不是同一张，导致边缘亮色"锯齿"；改为抓桌面真实渲染窗口。macOS 上 `NSVisualEffectView` 天然取"窗口背后真实画面"，可绕开这个问题；若走截图方案，需处理动态壁纸与屏幕录制权限。
4. **单文件且内置字体**：MiSans 通过 `AddFontResourceExW(FR_PRIVATE)` 进程私有注册，不安装系统字体；macOS 对应 `CTFontManagerRegisterFontsForURL(..., kCTFontManagerScopeProcess, ...)`。
5. **数据默认 `%LOCALAPPDATA%`、可便携覆盖**：单 exe 放桌面/下载目录不该在旁边生成 data；macOS 对应 `~/Library/Application Support/ChaoxingCountdown/`。
6. **诊断优先**：扫码日志、字体/托盘自检、截图流水线，为远程支持朋友而设计；macOS 版保留等价能力。
7. **隐私**：只读学习通、不保存明文密码、日志不记 cookie。

---

## 3. macOS 目标架构与选型

### 3.1 目标形态

- 双击 `.app` 启动（可放在"应用程序"或任意文件夹；用 zip/dmg 发送给朋友）；
- 菜单栏（而非 Dock）常驻图标，可折叠/恢复窗口；
- 桌面小组件：无边框圆角、毛玻璃、永远在普通窗口之后、壁纸之上；
- 托盘菜单：显示/隐藏、立即刷新、打开设置、使用说明、关于与许可、退出；
- 数据存 `~/Library/Application Support/ChaoxingCountdown/`，账号密码存 Keychain；
- 内置 MiSans，安装包体可接受（约 60-120MB，视 UI 框架）。

### 3.2 四种技术路线对比

| 路线 | 复用 Windows 代码 | 视觉效果 | 开发量 | 主要风险 | 结论 |
|---|---|---|---|---|---|
| **A. Python + PySide6 + PyObjC** | `core/`、`vendor/`、测试全部复用；UI 重写 | 好（自绘卡片/Pillow 模糊或 NSVisualEffectView 混合） | 中 | Qt 与 NSWindow 层级/毛玻璃桥接需要试；包体较大 | **推荐首选** |
| B. Python + Tkinter + PyObjC | UI 代码可大部分保留（widget/glassui/dialog） | 中（透明/圆角/阴影在 Tk 上受限） | 小-中 | Tk macOS 透明窗口、窗口层级 hack 不稳定 | 备选（快速 MVP） |
| C. Swift + SwiftUI/AppKit | 只复用协议知识，全部重写 | 最好（原生） | 大 | 学习通客户端/加密/二维码逻辑要重写；Apple 开发账号 | 长期最佳；预算充足时选 |
| D. Electron/Tauri | 无法复用 Python core，需重写客户端 | 好 | 大 | 需要 Node/Rust 重写网络层；体积大 | 不推荐 |

**推荐 Track A 的理由**：核心业务（学习通协议、扫码、解析、缓存、时间模型、测试）占项目价值的 80%，且完全是纯 Python（requests/pycryptodome），跨平台零改动；把不可移植的约 2000 行 Win32/Tk 平台层换掉即可。PySide6 自带 macOS 菜单栏托盘（QSystemTrayIcon）、单实例（QLocalServer）、字体加载（QFontDatabase.addApplicationFont）、屏幕截图，比 Tk 更稳。

**如果两周内必须跑起来**：Track B（Tk + PyObjC）最小改动能最快出 MVP，但要接受"圆角窗口可能带矩形背景/阴影不自绘"等视觉妥协，并在目标机型上实测透明。

### 3.3 Windows → macOS 能力映射表

| Windows 实现 | 作用 | macOS 对应方案 | 注意点 |
|---|---|---|---|
| `SetWindowPos(HWND_BOTTOM)` + WndProc 子类化 | 永远最低层 | `NSWindow.setLevel_()` + `collectionBehavior` | 用 `CGWindowLevelForKey(kCGDesktopIconWindowLevelKey)+N` 或 `desktopWindow` 级；实测与 Finder 图标/普通窗口/全屏 App 的叠放 |
| `WS_EX_TOOLWINDOW` | 不出现在 Alt+Tab | `NSApp.setActivationPolicy_(NSApplicationActivationPolicyAccessory)` + Info.plist `LSUIElement` | 无 Dock 图标；需确认 Tk/Qt 焦点与输入法不受影响 |
| `overrideredirect` + `-transparentcolor` | 无边框/透明 | `styleMask=.borderless`、`isOpaque=false`、`backgroundColor=.clear`、layer 圆角 | Tk 的逐像素透明不可用；PySide 可用 `WA_TranslucentBackground` + 自绘 |
| 壁纸截图 + Pillow 模糊 | 毛玻璃 | **首选** `NSVisualEffectView(.behindWindow, .underWindowBackground/.hudWindow)`；备选 CGWindow 截图 + CoreImage/Pillow 模糊 | 原生方案自动跟随动态壁纸、无需屏幕录制权限；自绘方案需要权限且处理多显示器 |
| `SPI_GETWORKAREA` | 完整显示/避任务栏 | `NSScreen.visibleFrame`（已排除菜单栏/Dock） | 多显示器取 `screenWithRect`；监听 `NSApplication.didChangeScreenParametersNotification` |
| 125% DPI 缩放（theme.px） | 尺寸换算 | Retina `backingScaleFactor`（2x）；逻辑点坐标 | Tk 用 `tk scaling`；Qt 自动 HiDPI；图标/模糊图要按 scale 生成 |
| DPAPI `CryptProtectData` | 加密存密码 | **Keychain**（`kSecClassGenericPassword`，或 `keyring` 库） | 未签名 app 访问 Keychain 可能弹窗/被拒；正式分发需签名 |
| HKCU Run 自启 | 开机自启 | `~/Library/LaunchAgents/*.plist`（RunAtLoad）或 `SMAppService.mainApp.register()`（macOS 13+） | 沙盒/签名要求；关闭时要移除对应项 |
| `CreateMutexW` + show.request 文件 | 单实例 | `flock` 锁文件 + `NSDistributedNotificationCenter`/`NSWorkspace.open` 唤起 | 多用户/多 Space 边界；二次启动激活已有 app |
| `Shell_NotifyIcon`（pystray） | 托盘 | `NSStatusItem`（PyObjC）或 pystray macOS 后端 | pystray 在 macOS 需 pyobjc；`run_detached()` 与主 loop 的配合见其 FAQ |
| `PrintWindow` 截桌面 | 动态壁纸取图 | `CGWindowListCreateImage`/`screencapture`（需屏幕录制权限） | 原生 NSVisualEffectView 可绕过；截图方案必须处理首次授权+重启 |
| `ImageGrab.grab(bbox=...)` | 截图自检 | `screencapture -x -R x,y,w,h` / `CGWindowListCreateImage` | 权限；Retina 下返回 2x 像素 |
| PyInstaller onefile `.exe` | 分发 | PyInstaller `--windowed` 生成 `.app`；zip/dmg 分发 | 需要 codesign/notarize 才能避免 Gatekeeper 拦截；见 §4.12 |
| MiSans `AddFontResourceExW` | 内置字体 | `CTFontManagerRegisterFontsForURL(..., kCTFontManagerScopeProcess, ...)` | 进程退出自动释放；Tk/CoreText 家族名匹配 |
| `--font-check` / `--tray-check` | 自检 | 保留同名隐藏参数，写 JSON 到数据目录 | 验收脚本同步改造 |
| `qr_debug.log` / `data/` | 诊断/持久化 | 路径改为 `~/Library/Application Support/...` | 日志同样脱敏 |

---

## 4. 逐项移植设计

> 下面每节给出"目标行为 → macOS 实现方式 → 代码骨架 → 验证方法"。代码骨架在 §10.A 汇总。

### 4.1 桌面层窗口（F6）——最关键、最容易翻车

**目标**：窗口位于壁纸之上、所有普通应用窗口之下；打开浏览器/编辑器会遮住它；Mission Control/多 Space 行为可接受。

**方案**（AppKit，PySide/Tk 均可在拿到 NSWindow 后设置）：

```python
# 拿到 NSWindow：PySide 用 QWindow.winId() → NSView.window()；Tk 用 winfo_id() → NSView.window()
from AppKit import (
    NSApp, NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorStationary, NSWindowCollectionBehaviorIgnoresCycle,
    NSApplicationActivationPolicyAccessory,
)
from Quartz import CGWindowLevelForKey, kCGDesktopIconWindowLevelKey, kCGDesktopWindowLevelKey

def make_desktop_level(ns_window):
    level = int(CGWindowLevelForKey(kCGDesktopIconWindowLevelKey)) + 2
    # 备选：int(CGWindowLevelForKey(kCGDesktopWindowLevelKey))，会位于桌面图标之下
    ns_window.setLevel_(level)
    ns_window.setCollectionBehavior_(
        NSWindowCollectionBehaviorCanJoinAllSpaces
        | NSWindowCollectionBehaviorStationary
        | NSWindowCollectionBehaviorIgnoresCycle
    )
    ns_window.setMovableByWindowBackground_(True)  # 允许拖动卡片空白处

# 无 Dock 图标（可选）
NSApp.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
```

参考窗口 level 数值：`desktopWindow = -2147483623`、`desktopIconWindow = -2147483603`、`normal = 0`（见 §10.E 链接）。**不要直接假设**某个 level 在所有 macOS 版本/多显示器/Stage Manager 下都表现一致，必须实测 §7.4 清单。

需要重点验证：
- 浏览器/编辑器最大化时是否被遮挡（期望：被遮挡）；
- Finder 桌面图标、Dock、菜单栏的叠放关系；
- 触发"显示桌面"（F11/触控板四指分开/热区）时窗口是消失还是保留；
- Mission Control、切换 Space、全屏 App、Stage Manager 下是否出现在合理 Space；
- 多显示器热插拔、显示器排列变化；
- 休眠唤醒、锁屏解锁后是否仍在桌面层。

### 4.2 毛玻璃（F5）

**首选：NSVisualEffectView（原生 behind-window 模糊）**

- 在窗口内容层放 `NSVisualEffectView`（`material = .underWindowBackground` 或 `.hudWindow`，`blendingMode = .behindWindow`，`state = .active`），设置 `wantsLayer` + 圆角 `cornerRadius`/`masksToBounds`；
- 好处：自动跟随 wallpaper（含 macOS 动态壁纸）、不需要屏幕录制权限、性能好；
- 难点：需要把 effect view 与 UI 内容正确叠放（effect 在下、自绘内容在上）；PySide 下可通过 `QWindow` 的 NSView 层级操作，或用 `NSVisualEffectView` 作为窗口 contentView 的底层 subview；Tk 下比较 hack。

**备选：截图 + 模糊（复刻 Windows 方案）**

- 用 `CGWindowListCreateImage` 截当前窗口区域背后的桌面（含壁纸），Pillow/CoreImage 高斯模糊 + 圆角遮罩；
- 需要"屏幕录制"权限（见 §4.13），首次启动要引导用户授权并重启 app；
- 动态壁纸：截图能得到实际画面，但可能包含桌面图标（需裁掉/或只截壁纸层窗口），实现复杂；
- 无权限时回退纯色卡片（现有 `glass_effect=false` 逻辑可直接复用）。

**建议**：macOS 版先用 NSVisualEffectView 做原生毛玻璃；只有当客户坚持"卡片内容也要模糊壁纸"时才混合使用截图方案。注意产品差异：Windows 版玻璃是"卡片内部模糊壁纸"，macOS 原生效果是"窗口背后模糊"，观感不同，需要产品 owner 确认（§4.14）。

### 4.3 字体（F13）

现有代码：`ui/fonts.py` 检测系统 `MiSans` 家族，按字重映射（Regular/Medium/Demibold/Semibold）；单 exe 内置 4 个 ttf 并通过 GDI 私有注册。

macOS 对应：

```python
from CoreText import CTFontManagerRegisterFontsForURL, kCTFontManagerScopeProcess
from Foundation import NSURL

def register_bundled_fonts(font_paths):
    for path in font_paths:
        url = NSURL.fileURLWithPath_(path)
        ok, err = CTFontManagerRegisterFontsForURL(url, kCTFontManagerScopeProcess, None)
        # 注意：返回值/错误对象在不同 PyObjC 版本可能是 tuple 或 bool，需兼容
```

要点：
- 字体随 `.app` 放到 `Contents/Resources/assets/fonts/`，运行时注册（进程作用域，不装系统字体、不需管理员权限）；
- Tk 的字体枚举在 macOS 走 CoreText，注册后 `tkfont.families()` 通常能看到 `MiSans`；**PySide 可直接 `QFontDatabase.addApplicationFont(path)`**（更省事，进程内私有）；
- 中文回退：MiSans 覆盖 CJK；若注册失败回退系统 `PingFang SC`（字体名）。
- 许可：MiSans 为小米版权所有、可免费商用；本项目仅随程序内置用于界面显示、不单独分发字体文件；需在"关于与许可"里展示声明（现有文案可直接改写，见 `packaging/第三方说明与许可.txt`）。Mac 版取字体：从官方 `https://hyperos.mi.com/font-download/MiSans.zip` 下载，取 4 个 ttf 放 `assets/fonts/`，构建时打进 Resources。

### 4.4 菜单栏托盘（F9）

两条路：
1. **PySide6 `QSystemTrayIcon`**：最省事，菜单用 `QMenu`；显示/隐藏窗口、刷新、设置、文档、退出直接回调；macOS 上显示在菜单栏右上角。
2. **PyObjC `NSStatusItem`**：更原生可控（图标、模板图、菜单、点击行为）；适合 SwiftUI/AppKit 或 Tk 方案。

注意：
- 菜单栏图标建议用**模板图**（Template Image，黑色带 alpha），自动适配浅色/深色菜单栏；Windows 的彩色 `app.ico` 在 macOS 菜单栏观感不佳，建议另做 16/32px 单色图标（或用 SF Symbols 风格自绘）；
- 折叠 = `window.orderOut_(None)` / `hide()`；恢复 = `orderFront_(None)` 并重新设置 level/collectionBehavior（orderOut 后层级可能重置）；
- 托盘菜单里"使用说明/关于与许可"要能打开内嵌文档（macOS 可用 `NSWorkspace.openURL` 打开 Resources 里的 txt，或用自绘的帮助窗口）；
- pystray 若沿用：macOS 需要 pyobjc，且按官方 FAQ 用 `run_detached()` 与主 UI loop 配合（参考 §10.E）；但 Tk 主 loop 与 NSStatusItem 的兼容性要做 PoC。

### 4.5 单实例与唤起（F10）

推荐实现（简单可靠）：

```python
import fcntl, os
lock_path = os.path.expanduser("~/Library/Application Support/ChaoxingCountdown/instance.lock")
lock = open(lock_path, "w")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    # 已有实例：发分布式通知，让旧实例显示窗口/设置
    from Foundation import NSDistributedNotificationCenter
    NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_(
        "com.yourname.chaoxingcountdown.show", None)
    return 0
# 首个实例：注册通知观察者，收到后 orderFront + 可选打开设置
```

或更 Apple 的做法：`NSRunningApplication` 检测 + `NSWorkspace.sharedWorkspace().openApplication_atURL_configuration_` 激活已有 app（需要 bundle ID）。注意 `LSUIElement=true` 的 app 默认不显示 Dock 图标，二次启动"唤起"要靠通知或打开窗口 URL scheme；建议配一个 `chaoxingcountdown://show` URL scheme，双击/脚本可直接唤起。

### 4.6 开机自启（F11）

- macOS 13+ 推荐 `SMAppService.mainApp.register()`（系统登录项，无需 LaunchAgent 文件；需要 app 签名，用户可在"系统设置 → 通用 → 登录项"看到）；
- 兼容旧系统/未签名内部版本：`~/Library/LaunchAgents/com.yourname.chaoxingcountdown.plist`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC ...>
<plist version="1.0"><dict>
  <key>Label</key><string>com.yourname.chaoxingcountdown</string>
  <key>ProgramArguments</key><array>
    <string>/Applications/作业倒计时.app/Contents/MacOS/作业倒计时</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Interactive</string>
</dict></plist>
```

- 开关逻辑：设置里切换时写入/删除 plist 并用 `launchctl bootstrap gui/$UID ...` / `bootout` 加载/卸载（或 SMAppService register/unregister）；
- 不能用 Windows 的 `HKCU Run` 逻辑；`core/settings.py` 的 `autostart_command()/apply_autostart()/is_autostart_enabled()` 需重写为平台抽象。

### 4.7 数据目录与凭证（F1/F16）

- 数据目录：`~/Library/Application Support/ChaoxingCountdown/`（`NSApplicationSupportDirectory`）；日志、缓存、cookie 都放这里；便携模式可选（app 同级 data/ 或 `portable.txt`，用于绿色版）。
- 账号密码：Keychain（`kSecClassGenericPassword`，service=`ChaoxingCountdown`，account=手机号）；Python 可用 `keyring`（macOS 后端）或 PyObjC Security。**不要再用 DPAPI**；也没有 Windows 的 DPAPI 等价物。
- Cookie：学习通 session cookie 属于敏感信息；可继续以 JSON 存 Application Support（权限 0600），或也放 Keychain（体积小但更新频繁，JSON 更实际）。确保不写进 exe/仓库/日志。
- profile/cache 同 Windows 结构，schema 保持；迁移无历史数据（macOS 是新平台），不需要兼容 Windows data。

### 4.8 登录与扫码（F1）——**直接复用**

- `vendor/xuexitong_client.py`：纯 requests，登录、课程、作业、详情解析与加密都与平台无关；
- `core/qrlogin.py`：passport2 的 uuid/enc、`/createqr`、`/getauthstatus/v2`、`/refreshQRCode`、`finalize` 全部纯 HTTP + PIL 生成二维码图片尺寸检测；直接跑；
- `core/service.py`：`scan()`、`qr_login_start/poll/refresh/cancel`、`status()`、`logout()`、`_probe_login()`（重试+课程兜底）都可复用；只需把 autostart/路径/凭证依赖替换；
- 风控/UA/超时逻辑保持不变；9010 需要验证码的课程保持"报错但不崩"；
- 诊断日志 `data/qr_debug.log` 继续保留（路径换成 Application Support），方便远程支持。
- 测试账号：用自己的学习通账号；扫码登录需要手机 App 与电脑同时在线（macOS 版 UI 上二维码显示/刷新/倒计时要与 Windows 一致）。

### 4.9 窗口行为（F4/F7/F8）

- **无边框 + 圆角 + 阴影**：AppKit `styleMask = .borderless`、`isOpaque=false`、`hasShadow=true`；或用 `NSVisualEffectView` 圆角。PySide：`Qt.FramelessWindowHint | Qt.Window`、`WA_TranslucentBackground`、自绘圆角 + `QGraphicsDropShadowEffect`（注意性能）。
- **拖动**：`setMovableByWindowBackground_(True)`（AppKit）或鼠标事件手动移动；拖动结束后保存位置；贴近边缘时的钳制用 `NSScreen.visibleFrame`。
- **完整显示**：每次 move/缩放/显示器变化后 clamp 到 `visibleFrame`（排除菜单栏/Dock）；监听 `NSApplication.didChangeScreenParametersNotification` 和 `NSWindowDidMoveNotification`。
- **滚轮/触控板**：PySide 用 `QWheelEvent.angleDelta()`/`pixelDelta()`；Tk 用 `<MouseWheel>`（macOS 上 delta 是整数单位，方向/惯性需实测）。平滑滚动用动画（现有 Windows 的像素级动画思路可搬）。
- **悬停工具条**：鼠标进入窗口顶部显示操作按钮（现有交互）；macOS 需要 `NSTrackingArea` 或 Qt `enterEvent`；
- **迷你模式**：切换尺寸/布局并重新 clamp；macOS 上窗口尺寸动画可用 `NSAnimationContext`。
- **位置记忆**：存 settings（逻辑点，不存像素）；Retina 下不要混用 point/pixel。

### 4.10 多显示器 / 缩放 / Dock（F7）

- 取窗口所在 `NSScreen`（`screenWithRect` / 窗口 `screen()`），用 `visibleFrame`（points）钳制；
- 监听显示器参数变化、菜单栏自动隐藏、Dock 位置变化；
- Retina：逻辑点窗口尺寸 = 现有 Windows 的"物理尺寸 / 1.25"（当前 475×700 物理 → 380×560 逻辑点，正好可作为 Mac 的 380×560pt 起点）；图片/模糊按 `backingScaleFactor` 生成 2x 图再下采样；
- 外接屏缩放（"更多空间"）下尺寸/字体要重新测量，不要硬编码像素。

### 4.11 自检与测试钩子（F17）

保留 Windows 的这些隐藏参数/日志（macOS 同名）：
- `--font-check`：写 JSON（数据目录）：内置字体文件列表、`CTFontManager` 注册结果、UI 框架实际解析到的字体家族；
- `--tray-check`：创建菜单栏图标 → 折叠（window.isVisible=False）→ 恢复（True）→ 写结果文件；
- `--screenshot` / `--screenshot-settings` / `--screenshot-qr`：截图自检，macOS 用 `screencapture -x -R` 或 `CGWindowListCreateImage`（需要屏幕录制权限；无权限时报错并提示）；
- `--demo`：假数据；`qr_debug.log` 继续写数据目录；
- 保留 `scripts/accept_portable.py` 思路：把 `.app` 复制到干净临时目录（或用 `open -a` 启动）→ 自检 → 截图 → 版本/资源校验。

### 4.12 打包 / 签名 / 公证 / 分发（F15）

- **输出**：`pyinstaller --windowed --name 作业倒计时 app.py` → `dist/作业倒计时.app`；把 `assets/fonts`、`assets/docs`、图标 `app.icns` 作为 `--add-data`/`--icon` 打进 bundle；用户双击 `.app` 即用。
- **Info.plist 关键项**：`CFBundleIdentifier`、`CFBundleName`、`CFBundleShortVersionString`、`CFBundleVersion`、`CFBundleIconFile`、`LSUIElement`（true = 无 Dock 图标，走菜单栏）、`NSHighResolutionCapable`=true、`LSMinimumSystemVersion`（建议 13/14）、`NSHumanReadableCopyright`。
- **签名**：`codesign --deep --force --options runtime --sign "Developer ID Application: ..." 作业倒计时.app`；
- **公证**：`xcrun notarytool submit 作业倒计时.dmg --apple-id ... --team-id ... --password ... --wait`，成功后 `xcrun stapler staple`；
- **没有开发者账号的过渡方案**：不签名/adhoc 签名的 app，朋友下载后需右键"打开"或 `xattr -dr com.apple.quarantine 作业倒计时.app`；也可以打包成 zip/dmg 并写清楚说明。**注意：Gatekeeper 拦截是 macOS 用户的第一道坎，交接文档必须写清楚。**
- **Universal 二进制**：用 python.org 的 universal2 Python + `--target-arch universal2`（Intel + Apple Silicon 都能跑）；若只发 Apple Silicon 可省体积但要说明；
- **自动更新**：本期不做；如需，考虑 Sparkle（Swift）或自建版本检查下载 zip（需签名）。
- `.app` 不是"单文件"，但对用户来说是一个可双击的应用包；分发时可 zip 成单个文件或用 dmg。若要"看起来只有一个文件"，dmg 是最接近的体验。

### 4.13 权限清单（macOS）

| 权限 | 何时需要 | 说明 |
|---|---|---|
| 屏幕录制（Screen Recording） | 若用截图/壁纸模糊方案 | 系统设置 → 隐私与安全性 → 屏幕录制；首次授权后需重启 app；无权限时回退纯色卡片 |
| 辅助功能（Accessibility） | 一般不需要 | 若做全局快捷键/模拟输入才需要 |
| 网络 | 访问学习通 | 默认允许；公司/校园网可能有代理 |
| 通知（Notifications） | 若做到期提醒（当前无） | 可选 |
| 钥匙串（Keychain） | 保存密码 | 未签名 app 访问可能弹窗；签名后更稳定 |
| 登录项（Login Items） | 开机自启 | 系统设置里可关闭 |

### 4.14 与 Windows 行为不同、需要产品决策的点

1. **"显示桌面"（F11/触控板四指）**：Windows 的 Win+D 会把普通窗口全部最小化（本组件也会被藏）；macOS 的 Show Desktop 对负层级窗口行为不同，需实测并决定"随桌面隐藏"还是"保留"。
2. **Mission Control / 多 Space**：桌面层窗口建议 `canJoinAllSpaces`（所有桌面都可见）还是仅当前 Space？默认推荐所有 Space + stationary。
3. **菜单栏 vs Dock**：推荐菜单栏常驻（`LSUIElement`），无 Dock 图标；设置里可给用户选择。
4. **毛玻璃观感**：原生 NSVisualEffectView（背后模糊）vs Windows 式"卡片内壁纸模糊"，选一个；建议原生。
5. **窗口层级**：永远最低层 vs 可选择置顶（Windows 已有"桌面层/置顶"开关）；macOS 保留同样开关，但"置顶"用 `.floating` level。
6. **自启动**：SMAppService vs LaunchAgent，取决于签名/最低系统版本。
7. **最低 macOS 版本**：建议 macOS 13 Ventura+（SMAppService 可用）；要支持 12 则用 LaunchAgent。
8. **分发方式**：签名+公证（$99/年 Apple Developer）vs 右键打开说明；决定朋友使用门槛。
9. **单文件要求**：macOS 上双击运行需要 `.app` bundle（可以是单文件 exe 的等价物，但不是裸二进制）；用 dmg/zip 分发。

---

## 5. 模块级改造清单

| 文件/目录 | 动作 | 说明 |
|---|---|---|
| `core/models.py` | **复用** | 数据契约、设置默认值、时间工具；macOS 无需改 |
| `core/service.py` | **复用**（小改） | 替换 autostart/路径/凭证注入；WiFi/代理逻辑不变；`--demo` 分支保留 |
| `core/qrlogin.py` | **复用** | 纯 HTTP；SSL/UA 不变 |
| `core/cache.py` | **复用** | 路径由 settings 注入；JSON schema 不变 |
| `core/qrlog.py` | **复用** | 日志路径同数据目录 |
| `core/mock.py` | **复用** | 演示数据 |
| `core/credentials.py` | **重写** | DPAPI → Keychain（`keyring` 或 Security framework）；接口 `save/load/clear/has` 保持不变 |
| `core/settings.py` | **重写平台部分** | `_app_dir/_data_dir/autostart_*`；保留设置合并/校验逻辑 |
| `vendor/xuexitong_client.py` | **复用** | requests + AES 跨平台；不要改协议 |
| `ui/deskwin.py` | **删除/替代** | 新建 `ui/macos_window.py`（NSWindow level/collection/clamp） |
| `ui/glass.py` | **部分复用** | Pillow blur/圆角/描边算法保留；新建 `ui/macos_glass.py`（NSVisualEffectView 或 CGWindow 截图来源） |
| `ui/widget.py` | **重写/大改** | 平台层调用替换；布局/交互逻辑可作为规格参考 |
| `ui/glassui.py` / `ui/theme.py` | 可复用（Tk）/重写（Qt） | 颜色/圆角/字体尺寸规范可沿用 |
| `ui/fonts.py` | 适配 | 内置字体注册（CTFontManager / QFontDatabase）；FixedText 等宽数字逻辑可复用 |
| `ui/tray.py` | 适配/重写 | QSystemTrayIcon 或 NSStatusItem；文档入口 |
| `ui/settings_dialog.py` / `ui/qr_dialog.py` | 可复用（Tk）/重写（Qt） | 规格：二维码 200px、2s 轮询、150s 有效、刷新/取消 |
| `app.py` | 重写平台初始化 | 保留 argparse、单实例/截图/自检流程；去掉 Win32 DPI/mutex |
| `tests/test_parsers.py`、`test_qrlogin.py`、`test_core.py` | **复用**（少量 skip） | 纯逻辑；autostart/Win32 相关用例按平台跳过 |
| `tests/test_fonts_glass.py` | 部分复用 | Pillow 遮罩/模糊可测；Windows 壁纸捕获用例删除/改 mock |
| `tests/test_deskwin.py` | 删除/重写 | 改为 macOS 窗口层级集成测试（需 GUI 会话） |
| `tests/test_packaging.py` | 重写 | 改为 macOS 路径/自启/Keychain（mock） |
| `tests/test_e2e.py` | 重写 | 适配 `.app` 与 `screencapture` 自检 |
| `scripts/build_single_exe.ps1` | **重写** → `scripts/build_macos_app.sh` | PyInstaller `.app` + icon + Resources + codesign/notarize 模板 |
| `scripts/accept_portable.py` | 重写 | macOS 验收（见 §7.3） |
| `scripts/install_misans.py` | **不移植** | macOS 版字体直接内置；不需要下载安装器 |
| `scripts/make_icon.py` | 复用/改 | Pillow 生成 PNG → `iconutil` 生成 `.icns`（16/32/64/128/256/512） |
| `packaging/使用说明.txt` / `第三方说明与许可.txt` | 重写 | macOS 版路径/权限/字体许可说明 |
| `packaging/DMG` 模板、`README` | 新增/更新 | 分发说明 |

**建议新建目录结构（macOS 版）**：

```
chaoxing-mac/
  app.py
  core/            # 从 Windows 复用
  vendor/          # 从 Windows 复用
  ui/              # 平台无关 UI 规格 + macos 专用
    macos_window.py
    macos_glass.py
    macos_tray.py
    fonts.py
  assets/
    app.icns       # macOS 图标
    trayTemplate.png / trayTemplate@2x.png
    fonts/         # MiSans 4 个 ttf（不进 git，构建时取）
    docs/
  tests/
  scripts/
    build_macos_app.sh
    accept_macos_app.py
  packaging/
```

---

## 6. 分阶段实施计划（建议）

> 假设 1 名有 macOS/Python 经验的开发者；时间为粗略估算，含联调/测试。

### P0 —— 跑通核心与最小窗口（约 2-4 天）

- 在 Mac 上搭 Python 3.12（Universal2）+ venv，`pip install requests pillow pycryptodome`；
- 复制 `core/`、`vendor/`、`tests/`（先跑纯逻辑测试）；
- 命令行脚本/最小窗口登录 + 扫描，拉出真实作业列表；
- Keychain 保存密码、cookie 存 Application Support；
- 验收：`python -m unittest discover -s tests`（去掉 Win32/桌面层相关）全绿；真实账号能扫码/密码登录并列出作业。

### P1 —— 窗口与桌面层 MVP（约 3-5 天）

- PySide6 或 Tk 主窗：无边框、圆角、位置记忆、滚轮滚动、迷你模式；
- NSWindow level + collectionBehavior + 多显示器 clamp；
- 菜单栏托盘图标、显示/隐藏、退出；
- 单实例（flock + 通知）；
- 验收：§7.4 中 F5/F6/F7/F8/F9/F10 相关项通过（先不要求毛玻璃）。

### P2 —— 视觉（毛玻璃/字体/动画）（约 3-5 天）

- NSVisualEffectView 或截图模糊方案 + 圆角/阴影；
- 内置 MiSans（CTFontManager/QFontDatabase），验证干净 Mac；
- 悬停工具条、倒计时字体/颜色、主题（浅色/深色菜单栏自动适配）；
- 验收：视觉走查（截图对比 Windows 版），F5/F13 通过。

### P3 —— 打包分发（约 2-3 天）

- PyInstaller `.app` + `iconutil` 图标 + Resources（字体/文档）；
- 自检 `--font-check` / `--tray-check` / 截图；
- codesign + notarize（有账号）或右键打开说明（无账号）；
- zip/dmg 分发；干净 Mac 测试；Gatekeeper 路径；
- 验收：§7.4 全部 F1-F17 在干净 Mac 上通过。

### P4 —— 打磨与回归（约 3-5 天）

- 屏幕录制/Keychain 权限引导；错误提示；二维码风控处理；
- 性能（空闲 CPU/内存）、休眠唤醒、多 Space/Stage Manager；
- 验收脚本 + 文档 + 版本 1.0.0（macOS）发布。

---

## 7. 测试与验收

### 7.1 现有 187 个测试的可复用性

| 测试文件 | 数量 | macOS 处理 |
|---|---|---|
| `test_parsers.py` | 25 | 全部复用（纯解析） |
| `test_qrlogin.py` | 46 | 全部复用（mock HTTP/PNG） |
| `test_core.py` | 41 | 复用，涉及 autostart/Win32 的用例加平台 skip |
| `test_fonts_glass.py` | 33 | Pillow 部分复用；PrintWindow/壁纸捕获用例删除或 mock |
| `test_deskwin.py` | 23 | **删除**，改写为 macOS 层级集成测试 |
| `test_packaging.py` | 14 | 重写（Application Support/LaunchAgent/Keychain mock） |
| `test_e2e.py` | 5 | 重写（`.app` 启动 + screencapture 自检） |

### 7.2 macOS 新增测试

- 单元：Keychain mock、路径、LaunchAgent 写入/删除、单实例锁、字体注册（可在 CI 用 mock 的 CTFontManager wrapper）。
- 集成（本机 GUI）：窗口 level 断言（`window.level()` 数值）、`isVisible`、折叠/恢复、多显示器 clamp（用 mock NSScreen 不可行，需真机）。
- 手工（必须）：§7.4 清单。
- CI（GitHub Actions `macos-14`）：只能跑不依赖 WindowServer 的单元测试；GUI/截图/菜单栏测试需本地 runner。

### 7.3 验收脚本改造

把 `scripts/accept_portable.py` 的 Windows 逻辑等价改写成 `scripts/accept_macos_app.py`：

1. 把 `.app` 复制到临时空目录（用 `open -a` 或直接执行 `Contents/MacOS/作业倒计时` 加参数）；
2. `--font-check` → 读数据目录 JSON：内置字体注册成功、UI 框架识别 MiSans；
3. `--tray-check` → 写 JSON：菜单栏图标创建成功、折叠/恢复状态；
4. `--demo --screenshot` → 生成 PNG，检查尺寸 > 300×400、大小 > 10KB；
5. 检查版本（`CFBundleShortVersionString`）、图标（`.icns` 存在/有效）、无外置资源依赖；
6. 数据目录：默认不写 app 旁；app 旁 `data/` 或 `portable.txt` 时便携；
7. 汇总 PASS/FAIL，退出码 0/1。
8. Gatekeeper/签名检查（`codesign -dv --verbose=4`、`spctl --assess --type execute`）可选。

### 7.4 手工验收清单（复制到任务里逐项打勾）

- [ ] 干净 Mac（无 Python、无 MiSans）双击 .app 能启动；首次 Gatekeeper 流程可完成
- [ ] 无 Dock 图标时，菜单栏图标出现；有 Dock 图标时行为符合产品决定
- [ ] 扫码登录：二维码可显示/刷新/倒计时/手机确认；登录成功进入列表
- [ ] 密码登录、登出、记住账号（Keychain）
- [ ] 真实课程扫描与网页端一致；未交作业过滤正确；缓存重启后先显示再刷新
- [ ] 倒计时每秒走；跨截止重排；已截止/6h/24h/3天颜色正确；无截止时间处理
- [ ] 多 DDL 触控板双指/鼠标滚轮滚动；惯性/指示条
- [ ] 桌面层：浏览器最大化遮挡组件；退回桌面可见；Finder 图标关系
- [ ] Mission Control / 多 Space / 全屏 App / Stage Manager 行为（产品确认）
- [ ] 屏幕边缘拖动不越界；换分辨率/缩放/外接屏后完整可见
- [ ] 迷你模式切换/恢复；位置记忆
- [ ] 菜单栏：显示/隐藏、立即刷新、打开设置、使用说明、关于与许可、退出
- [ ] 单实例：折叠后再次双击 .app 唤起
- [ ] 开机自启开关生效（重启验证）；关闭后登录项移除
- [ ] 休眠唤醒、锁屏解锁、显示器热插拔
- [ ] 内置 MiSans 生效（字体自检）；无字体时回退可读
- [ ] 屏幕录制权限（若用截图模糊）：拒绝时回退纯色且不崩；授权后重启生效
- [ ] 打包产物在另一台干净 Mac 打开；数据目录/Keychain 权限正常；卸载无残留
- [ ] 空闲 CPU < 2%、内存 < 300MB、滚动/模糊不卡顿

---

## 8. 风险与坑（按优先级）

| 风险 | 影响 | 应对 |
|---|---|---|
| Tkinter macOS 透明/圆角/阴影支持差 | 毛玻璃卡片可能变矩形/黑底 | 优先 PySide6；或 PyObjC 直接操作 NSWindow；PoC 后再定架构 |
| 窗口 level 在所有 macOS/多显示器/Stage Manager 下表现不一致 | 桌面层失效/被 Dock 遮挡 | 真机矩阵测试；提供"置顶"开关兜底；用户可切换层级 |
| 屏幕录制权限（截图方案） | 首次使用功能不完整/需要重启 | 授权引导 + 无权限回退纯色；把权限写进 FAQ |
| Gatekeeper/未签名 app | 朋友打不开 | 有开发者账号则签名+公证；否则右键打开说明 + zip/dmg |
| Keychain 在未签名 app 上弹窗/拒绝 | 无法保存密码 | 引导用户允许；签名后解决；失败则只保存 cookie（扫码登录） |
| MiSans 字体许可 | 分发合规 | 仅在 app 内使用、不单独分发字体文件；随包附许可声明；官方许可链接 |
| 学习通接口变化/风控 9010 | 扫描失败 | 复用现有错误处理与日志；提示稍后重试；不要尝试绕过验证码 |
| 动态壁纸/多显示器导致毛玻璃错位 | 观感问题 | 优先 NSVisualEffectView；截图方案要监听屏幕变化并重抓 |
| onefile/.app 启动慢、首次扫描被杀软扫描 | 用户以为卡死 | 启动 splash/进度提示；文档说明；不要把大资源放启动关键路径 |
| 无 git 历史 | 交接/回滚困难 | 交接前 `git init` 并打 tag；见 §9.1 |
| 没有 Mac 开发机/Apple 账号 | 无法打包/签名 | 提前准备 macOS 13+ 机器 + $99 开发者账号（若分发） |
| 产品差异未确认（原生 vs 复刻） | 返工 | 先和 owner 确认 §4.14 的 9 个决策 |

---

## 9. 交接环境与物料

### 9.1 从 Windows 带走什么

当前 `D:\chaoxing` **没有 git 仓库**（重要！建议先执行 `git init` + 首次提交并打 tag `v1.1.0-windows`，再交接）。

在 Windows 上生成「交接源码包」（显式列出目录，避免把 .venv/data/dist/字体带进去）：

```powershell
cd D:\chaoxing
Compress-Archive -Force -DestinationPath D:\chaoxing\交接-源码包-v1.1.0.zip -Path `
  app.py,requirements.txt,README.md,core,vendor,ui,tests,scripts,docs,assets,packaging,shots
```

> 注意：`data\`（cookie/DPAPI 凭据）、`.venv\`、`dist\`、`build\`、任何 `*.ttf` 绝对不能进交接包。

需要带走（建议打包成源码 zip，**不要带**下面列表之外的东西）：

```
app.py
core/  vendor/  ui/  tests/
scripts/（保留 make_icon.py、accept_portable.py 作为参考；ps1 供参考）
assets/app.ico
docs/ARCHITECTURE.md
README.md
requirements.txt
packaging/使用说明.txt、第三方说明与许可.txt
shots/（UI 参考截图，可选）
```

**不要带走/不要提交**：
- `.venv/`（Mac 上重建）
- `data/`（**含 cookie、DPAPI 凭据、个人资料**，绝不外传）
- `dist/`、`build/`（构建产物）
- `__pycache__/`、`*.pyc`
- 任何 `*.ttf` 字体文件（构建时从官方获取；仓库不放字体文件）
- `shots/_*.png` 调试图（可清理）

### 9.2 Mac 开发环境

```bash
# 建议 macOS 13+，Xcode Command Line Tools
xcode-select --install

# Python 3.12（推荐 python.org universal2 安装包，带 Tk 8.6；或 Homebrew）
# 开发依赖（以 PySide6 路线为例）
python3 -m venv .venv
source .venv/bin/activate
pip install requests pycryptodome pillow pyside6 pyobjc-framework-Cocoa pyobjc-framework-Quartz pyinstaller
# 若沿用 Tkinter 路线：python.org 的 python 自带 tkinter；Homebrew 需 brew install python-tk
# 若沿用 pystray：pip install pystray six pyobjc-framework-Cocoa
```

### 9.3 账号/证书

- 学习通测试账号（登录/扫码需要手机 App）；
- Apple Developer Program（若要给朋友顺利分发：Developer ID Application 证书，$99/年，notarization 需要）；
- 没有账号：adhoc 签名 + 右键打开说明；Gatekeeper 会提示"无法验证开发者"；
- 建议准备两台 Mac（Apple Silicon + Intel，或至少一台干净 Mac）做验收。

### 9.4 首个两周任务建议

1. D1-D2：环境 + 跑通 core 测试 + 命令行登录扫描；
2. D3-D4：主窗 + 滚轮/迷你/位置 + 菜单栏图标 + 单实例（不要求毛玻璃）；
3. D5-D6：桌面层 level/collectionBehavior + 多显示器 clamp（真机矩阵）；
4. D7-D9：毛玻璃（NSVisualEffectView）+ 字体内置 + 视觉打磨；
5. D10-D12：打包 .app + 自检脚本 + 干净 Mac 验收 + 文档/FAQ；
6. 预留 2-3 天处理权限/Gatekeeper/收尾。

---

## 10. 附录

### A. macOS 关键代码骨架（PyObjC）

> 以下为 PoC 骨架，路径/类名按最终选型调整；**必须在目标 Mac 上验证**。

**A1. 拿 NSWindow（PySide6）**

```python
import objc
from AppKit import NSView

def ns_window_from_qwidget(widget):
    # Qt 的 winId() 在 macOS 上是 NSView 指针
    view = objc.objc_object(c_void_p=int(widget.winId()))
    return view.window()
```

**A2. 桌面层 level + collection behavior**

```python
from AppKit import (
    NSColor,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorStationary,
    NSWindowCollectionBehaviorIgnoresCycle,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
)
from Quartz import CGWindowLevelForKey, kCGDesktopIconWindowLevelKey

LEVEL_DESKTOP_ICON = int(CGWindowLevelForKey(kCGDesktopIconWindowLevelKey))

def apply_desktop_level(window, above_icons=True):
    window.setLevel_(LEVEL_DESKTOP_ICON + (2 if above_icons else 0))
    window.setCollectionBehavior_(
        NSWindowCollectionBehaviorCanJoinAllSpaces
        | NSWindowCollectionBehaviorStationary
        | NSWindowCollectionBehaviorIgnoresCycle
        | NSWindowCollectionBehaviorFullScreenAuxiliary
    )
    window.setOpaque_(False)
    window.setBackgroundColor_(NSColor.clearColor())   # 透明背景
    window.setHasShadow_(True)
    window.setMovableByWindowBackground_(True)
```

**A3. NSVisualEffectView 毛玻璃 + 圆角**

```python
from AppKit import (
    NSVisualEffectView, NSVisualEffectMaterialHUDWindow,
    NSVisualEffectBlendingModeBehindWindow, NSVisualEffectStateActive,
)

def attach_glass(host_view, frame, radius=16):
    effect = NSVisualEffectView.alloc().initWithFrame_(frame)
    effect.setMaterial_(NSVisualEffectMaterialHUDWindow)
    effect.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
    effect.setState_(NSVisualEffectStateActive)
    effect.setWantsLayer_(True)
    effect.layer().setCornerRadius_(radius)
    effect.layer().setMasksToBounds_(True)
    effect.setAutoresizingMask_(
        (1 << 1) | (1 << 4))  # NSViewWidthSizable | NSViewHeightSizable，数值以实际头文件为准
    host_view.addSubview_(effect)
    return effect
```

**A4. 内置字体注册**

```python
from CoreText import CTFontManagerRegisterFontsForURL, kCTFontManagerScopeProcess
from Foundation import NSURL

def register_fonts(paths):
    ok = 0
    for path in paths:
        url = NSURL.fileURLWithPath_(path)
        result = CTFontManagerRegisterFontsForURL(url, kCTFontManagerScopeProcess, None)
        # result 可能是 bool；不同 PyObjC 版本可能返回 (bool, error)
        if result is True or (isinstance(result, tuple) and result[0]):
            ok += 1
    return ok
```

**A5. 菜单栏图标（NSStatusItem）**

```python
from AppKit import NSStatusBar, NSMenu, NSMenuItem, NSImage

status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(-1)  # NSVariableStatusItemLength
button = status_item.button()
button.setImage_(NSImage.imageNamed_("trayTemplate"))
button.setTemplate_(True)

menu = NSMenu.alloc().init()
item_show = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("显示 / 隐藏窗口", "toggle:", "")
item_show.setTarget_(delegate)
menu.addItem_(item_show)
status_item.setMenu_(menu)
# 需要强引用 status_item / delegate，避免被回收
```

**A6. 单实例通知**

```python
from Foundation import NSDistributedNotificationCenter

SHOW_EVENT = "com.yourname.chaoxingcountdown.show"

def notify_existing():
    NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_(
        SHOW_EVENT, None)

# 首个实例：
NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_(
    delegate, "handleShow:", SHOW_EVENT, None)
```

**A7. Keychain（keyring 库）**

```python
import keyring

SERVICE = "ChaoxingCountdown"
keyring.set_password(SERVICE, phone, password)
password = keyring.get_password(SERVICE, phone)
keyring.delete_password(SERVICE, phone)   # 可能抛 PasswordDeleteError，需捕获
```

**A8. 屏幕区域截图（需要屏幕录制权限）**

```bash
screencapture -x -R 100,100,475,700 out.png
```

Python 可用 `subprocess.run(["screencapture", "-x", "-R", f"{x},{y},{w},{h}", path])`；Retina 下输出 2x 像素。

### B. Windows → macOS API 速查

| 需求 | Windows | macOS |
|---|---|---|
| 置底/层级 | `SetWindowPos(HWND_BOTTOM)` | `NSWindow.setLevel_` + collectionBehavior |
| 工作区 | `SystemParametersInfo(SPI_GETWORKAREA)` | `NSScreen.visibleFrame` |
| 无边框 | `overrideredirect` + `-transparentcolor` | `styleMask=.borderless`、`isOpaque=false`、layer 圆角 |
| DPI | `SetProcessDpiAwareness(2)` + 1.25 scale | `backingScaleFactor`（2x），逻辑点 |
| 托盘 | `Shell_NotifyIcon` | `NSStatusItem` / QSystemTrayIcon |
| 单实例 | Named mutex | `flock` + `NSDistributedNotificationCenter` |
| 自启 | HKCU Run | LaunchAgent / SMAppService |
| 加密存储 | DPAPI | Keychain |
| 截图 | `PrintWindow`/ImageGrab | `CGWindowListCreateImage` / `screencapture`（权限） |
| 字体私有注册 | `AddFontResourceExW` | `CTFontManagerRegisterFontsForURL(process)` / QFontDatabase |
| 打包 | PyInstaller exe | PyInstaller `.app` + .icns + codesign/notarize |
| 消息通知 | 托盘气泡（未用） | `UNUserNotificationCenter`（可选） |

### C. settings.json / cache 示例（macOS 路径）

```json
{
  "refresh_minutes": 30,
  "always_on_top": false,
  "layer_mode": "desktop",
  "window_x": 1200,
  "window_y": 600,
  "mini": false,
  "autostart": false,
  "demo_mode": false,
  "horizon_days": 90,
  "glass_effect": true
}
```

- 缓存 `scan_cache.json`：`{"schema_version": 1, "result": {...}}`，datetime 用 ISO 字符串；
- `Assignment` 字段：`uid/course/title/status/deadline/deadline_raw/url/index`；
- `ScanResult` 字段：`assignments/errors/course_count/scanned_at/duration_s/user_name/school/need_login/message`。

### D. 术语表

| 术语 | 含义 |
|---|---|
| DDL | deadline，作业截止时间 |
| 桌面层 | 永远位于普通窗口之后、壁纸之上的窗口层级 |
| 毛玻璃 | 背景模糊半透明卡片效果 |
| 单实例 | 同一时间只允许一个程序实例运行 |
| 内置字体 | 字体文件随程序分发并在进程内注册，不安装到系统 |
| 便携模式 | 数据放在程序同目录 data/，可整体拷贝 |
| 认证模式 | DPAPI/Keychain 保存账号密码，或 cookie 登录 |
| 9010 | 学习通风控验证码错误码（扫描时可能需要人工验证） |

### E. 参考资料

- Windows 版架构与决策记录：仓库 `docs/ARCHITECTURE.md`
- pystray FAQ（macOS `run_detached` 与主 loop 配合）：https://pystray.readthedocs.io/en/latest/faq.html
- NSVisualEffectView.blendingMode.behindWindow：https://developer.apple.com/documentation/appkit/nsvisualeffectview/blendingmode-swift.enum/behindwindow
- macOS 窗口 level 数值参考（desktopWindow / desktopIconWindow / normal）：https://nonstrict.eu/recordkit/api/electron/variables/WINDOW_LEVELS.html
- CoreText 字体注册（Toga 源码示例）：https://github.com/beeware/toga/blob/main/cocoa/src/toga_cocoa/libs/core_text.py
- PyInstaller + codesign 实践参考：https://github.com/timeless-residents/handson-pyinstaller-with-codesign
- macOS 服务管理（SMAppService / LaunchAgent）调研：https://github.com/robertelee78/swictation/blob/main/docs/macos-service-management-research.md
- MiSans 官方下载：https://hyperos.mi.com/font-download/MiSans.zip
- PyInstaller macOS 文档：https://pyinstaller.org/en/stable/usage.html#macos-specific-options

---

## 11. 交接确认清单（交接双方签字/勾选）

- [ ] 源码（不含 `.venv`/`data`/`dist`/字体）已从 Windows 传给 Mac
- [ ] Windows 版可运行、可打包、验收脚本可复现（187 tests、单 exe SHA256）
- [ ] 已读 `docs/ARCHITECTURE.md` 与本文
- [ ] macOS 开发环境/账号/测试账号可用
- [ ] 已确认 §4.14 的 9 个产品决策
- [ ] 已选定 UI 路线（A/B/C）并完成 PoC（透明窗口 + 桌面层 + 菜单栏）
- [ ] 里程碑计划与验收标准已对齐（§6/§7）
- [ ] 风险清单（§8）已评估，Gatekeeper/签名/权限方案已定
- [ ] 交接完成，后续由 macOS 开发者维护

---

*本文档基于 Windows v1.1.0 源码与两轮 QA 验收记录整理；macOS 具体 API 行为以目标机型实测为准。*
