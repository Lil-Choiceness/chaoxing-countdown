# 架构与实现契约（内部文档）

> 项目：学习通作业截止倒计时桌面小窗（D:\chaoxing）
> 更新：2026-11-08

## 1. 目标

读取学习通「加入的课程 → 未提交作业 → 截止时间」，在桌面常驻一个
可置顶的小窗，实时倒计时并在临期时变色提醒。只读，不提交任何内容。

## 2. 运行环境

- Windows 11，Python 3.12（项目自带虚拟环境）
- 运行时解释器：`D:\chaoxing\.venv\Scripts\python.exe`
- 无窗口启动：`D:\chaoxing\.venv\Scripts\pythonw.exe`
- 已装依赖：requests、pycryptodome（运行时）；pillow（仅开发自检截图用）
- GUI：tkinter（标准库，已验证可用；屏幕 2048x1152，缩放 125%）

## 3. 目录与写入范围

```
D:\chaoxing\
  app.py                     # 入口（UI 同学负责）
  core\models.py             # 契约（Lead，禁止其他人修改）
  core\mock.py               # 演示控制器（Lead）
  core\settings.py           # 设置读写/开机自启（core 同学）
  core\credentials.py        # DPAPI 凭据加密（core 同学）
  core\cache.py              # 扫描结果缓存（core 同学）
  core\service.py            # 真实控制器 ChaoxingController（core 同学）
  ui\theme.py ui\widget.py ui\settings_dialog.py   # UI 同学
  vendor\xuexitong_client.py # 第三方学习通只读客户端（Lead 引入，勿改）
  scripts\                   # 启动器/快捷方式/图标/截图工具（QA 同学）
  启动作业倒计时.vbs/.bat      # QA 同学
  tests\                     # 测试（按文件划分）
  data\                      # 运行时状态（cookie/缓存/凭据），勿手工改
  shots\                     # 自检截图
  README.md  requirements.txt  # QA 同学
```

其他人不要修改自己范围外的文件；`core/models.py` 是前后端唯一契约。
需要改契约先找 Lead。

## 4. 前后端契约

见 `core/models.py`。关键点：

- `Controller` 接口（`get_cached / scan / login / status / logout / save_settings / close`）。
- `Assignment`：course、title、status、deadline（naive 北京时间，None=未知）、url。
- `ScanResult`：包含 `assignments / errors / course_count / scanned_at / need_login / message`。
- `ScanProgress`：`stage / current / total / message`，`scan()` 在**工作线程**里通过
  callback 上报，UI 必须用 `root.after` 切回主线程。
- `scan()` 不应抛异常；未登录时返回 `need_login=True` 的 ScanResult；
  单课失败写入 `errors`（课程名）。
- 纯展示函数：`format_countdown / format_overdue / format_deadline /
  format_scanned_at / Assignment.urgency()`，UI 直接用，不要重复实现。

## 5. 真实控制器（core/service.py）要求

- 用 `vendor/xuexitong_client.py` 的 `ChaoxingClient`（只读接口，勿改网络目标）。
- cookie 与数据目录：`D:\chaoxing\data`（传 `config_dir`）。
- 凭据：`core.credentials` 用 Windows DPAPI 加密保存 `data\credentials.bin`
  （JSON: phone/password），禁止明文落盘。
- 扫描流程：
  1. `ensure_login()`；失败 → `need_login=True` 的 ScanResult。
  2. `fetch_courses()` 拿加入的课程（courseType=1）。
  3. 逐课 `fetch_homework()`（0.8s 节流）；对 `is_homework_pending` 的条目录详情
     `fetch_homework_detail()` 或直接 `parse_homework_detail`（详情请求间隔 ≥0.3s）。
  4. `nearest_datetime_for(deadline, today)` 补年份 → `Assignment.deadline`。
  5. 单课异常 → errors.append(课程名)，不中断。
  6. 结果保存到 `core.cache`；成功登录后保存 profile（姓名/学校）供 status 用。
  7. 上限保护：课程 ≤ 40 门、详情请求 ≤ 80 次；每次请求间检查 `cancelled()`。
- 风控（9010/antispider）：在 `ScanResult.message` 里给人话提示，不要重试轰炸。
- `status()` 不联网：依据本地 cookie 文件 + profile 缓存判断。
- `login()`：调用 `client.login()`；成功保存凭据+profile；失败返回
  `LoginState(False, 人话错误)`（响应可能是 GBK 乱码，需兜底文案）。

### 5.1 扫码登录（task-4 / task-5）

协议（2026-11-08 实测）：
1. `GET https://passport2.chaoxing.com/login?fid=&newversion=true&refer=https%3A%2F%2Fi.chaoxing.com`
   → 隐藏域 `#uuid`、`#enc`、`#doubleFactorLogin`、`#forbidotherlogin`；二维码图 `/createqr?uuid=…&fid=-1`。
2. `GET /createqr?uuid=…&fid=-1` → 270×270 PNG。
3. `POST /getauthstatus/v2`（form: enc/uuid/doubleFactorLogin/forbidotherlogin）→ JSON；
   `status=true` 成功；`type` 是字符串（3 等待、4 已扫码待确认、2 失效、6 取消、7 错误）。
4. `POST /refreshQRCode` → `{enc, uuid}`，重新取图。
5. 成功后 `GET https://i.chaoxing.com` 完成跳转，把 cookies 写入 `data/session_cookies.json`
   （`{name: value}`，与 vendor 一致），清掉密码凭据（切到 cookie 登录模式），
   用 `ChaoxingClient` 探测并 `fetch_profile`。

契约：`core/models.py` 的 `QrCode` / `QrStatus` / `QR_*`，
Controller 的 `qr_login_start/poll/refresh/cancel`；真实实现在 `core/qrlogin.py`，
演示实现在 `core/mock.py`；UI 在设置窗的「扫码登录」弹窗（2s 轮询、150s 有效期）。

## 6. UI 规格（ui/ + app.py）

### 视觉
- 无边框圆角卡片窗口，暗色主题；默认尺寸 400×560，迷你模式 400×92。
- 色板：BG `#16181D`、CARD `#1E2129`、CARD_HOVER `#252935`、BORDER `#2A2E38`、
  TEXT `#F2F4F8`、SUBTEXT `#9AA1AE`、MUTED `#6E7683`、ACCENT `#4C8DFF`、
  紧迫度：overdue `#8A8F98`、critical `#FF5D5D`、urgent `#FFA64D`、
  soon `#FFD166`、normal `#5CC8FF`、unknown `#6E7683`。
- 字体：`Microsoft YaHei UI`；倒计时用等宽数字（Consolas 或 Cascadia Mono）。
- 启动时 `ctypes` 设 DPI aware，避免模糊。

### 主窗结构（自上而下）
1. 顶栏 52px：状态点 + 标题「作业倒计时」+ 副标题（已登录·姓名/未登录/扫描中）；
   右侧按钮：刷新 ⟳、设置 ⚙、迷你 ▢、关闭 ✕（Label 模拟按钮，hover 高亮）。
   整条可拖动窗口（按住移动），位置记忆到设置 window_x/window_y。
2. 列表区：可滚动（Canvas + 内嵌 Frame + 鼠标滚轮）。按截止时间排序：
   未来（近→远）→ 已过期 → 截止未知。每条卡片：
   - 左侧 4px 紧迫度色条；课程名（9pt muted，截断）+ 右侧状态小字；
   - 作业标题（11pt，最多两行，超长省略）；
   - 倒计时（16-18pt bold，每秒刷新）+ 右侧截止时间（"11-12 23:59 周三"）；
   - 悬停背景变亮；点击用默认浏览器打开作业 url。
   - 过期卡片倒计时显示「已截止 · 超时 N 天」。
3. 底部 38px：「待交 N 个 · 最近 11-12 23:59」 + 右侧「更新于 今天 00:52」。
   扫描中显示进度文案 + 进度条（Canvas 3px）。
4. 空状态：未登录→「首次使用，点这里登录学习通」按钮；已登录无作业→「暂无待交作业 🎉」。
5. 迷你模式：状态点 + 「最近截止」+ 倒计时 + 作业名（单行截断），点击恢复。
6. 首次启动（无缓存且未登录）自动弹设置窗。

### 交互/线程
- `scan()` 放 `threading.Thread`，后台线程；进度/结果通过 `root.after(0, ...)` 回主线程。
- 每秒 tick 刷新倒计时（只更新 label 文案，不重建列表；无作业时也刷新底部相对时间）。
- 自动刷新：`after(refresh_minutes*60000)`；手动刷新按钮；扫描中禁用重复触发。
- 关闭：设置 cancelled 事件，destroy，`controller.close()`。
- 窗口置顶由设置 `always_on_top` 控制；置顶用 `-topmost`。
- 失败提示：列表顶部一条黄色/红色提示条，含 errors 数量与首条原因。

### 设置窗（Toplevel 420×580，暗色，居中父窗口）
- 账号：手机号/学号、密码（掩码）、「登录并验证」按钮、状态行、退出登录。
- 刷新间隔（5/10/15/30/60 分钟下拉）、窗口置顶勾选、开机自启勾选。
- 演示模式勾选（切换后即时重建控制器并刷新；真实模式下无账号时也可先看效果）。
- 保存并关闭 / 立即刷新。
- 登录成功：提示 + 关闭后主窗自动扫描一次。

### 开发自检参数
- `python app.py --demo`：用 `core.mock.MockController`。
- `python app.py --screenshot shots/ui_demo.png`：2.5s 后截图（PIL）并退出。
- `python app.py --demo --screenshot shots/ui_demo.png`
- `python app.py --demo --mini --screenshot shots/ui_mini.png`
- 截图后用 read_image 自查视觉，迭代到满意（中文不糊、不重叠、留白合理）。
- 窗口标题必须包含「作业倒计时」（测试脚本按标题找窗口）。

## 7. QA / 打包要求

- `scripts/make_shortcut.ps1`：在桌面创建「作业倒计时.lnk」，指向 wscript.exe +
  `D:\chaoxing\启动作业倒计时.vbs`，图标 `D:\chaoxing\assets\app.ico`。
- `scripts/make_icon.py`：用 Pillow 生成 256x256 图标（深色圆角 + 蓝色时钟/日历元素）。
- `启动作业倒计时.vbs`：用 pythonw 无窗口启动 app.py，路径绝对、工作目录正确。
- `tests/test_parsers.py`：用假 HTML 覆盖 vendor 的 parse_courses /
  parse_homework_detail / nearest_datetime_for / is_homework_pending。
- `tests/test_e2e.py` / `scripts/smoke_test.ps1`：demo 模式启动 + 截图 + 退出码检查。
- `README.md`：中文说明（功能/首次使用/快捷方式/刷新间隔/隐私与安全/常见问题/卸载）。
- `requirements.txt`；`assets/app.ico` 最终要生成。
- 所有测试用 `D:\chaoxing\.venv\Scripts\python.exe` 跑通后把证据（命令+输出摘要）报给 Lead。

## 8. 验收清单（Lead）

- [ ] `python app.py --demo --screenshot shots/ui_demo.png` 正常退出，截图视觉合格
- [ ] `python app.py --demo` 手动启动不闪退（限制运行时间后关闭）
- [ ] `python -m unittest discover -s tests` 全绿
- [ ] 真实登录链路：错误密码返回人话提示；登录成功后能扫出作业（需用户账号验证）
- [ ] 桌面快捷方式/启动器可用
- [ ] README 与目录一致，凭据为 DPAPI 加密、cookie 仅本地

## 9. 第二阶段：macOS 风格桌面小组件（2026-11-08 追加）

用户要求：做成桌面小组件形式、字体改 MiSans、毛玻璃效果、像 macOS 一样的视觉。

### 9.1 视觉方向

- 无边框圆角玻璃卡片（圆角 24~28 逻辑像素），桌面小组件比例（主窗 380×560）。
- **毛玻璃方案 = 壁纸模糊**：Windows 系统亚克力只能给矩形窗口 + 固定小圆角（≈8px），
  无法做 macOS 小组件的大圆角/高光/描边，因此改为「读取当前壁纸 → 按 Windows
  适配方式铺满主屏 → 按窗口屏幕坐标裁剪 → 高斯模糊 + 深色 tint + 饱和度增强 →
  圆角遮罩（边缘 AA 与壁纸预混）→ 画进无边框 Tk 窗口（四角透明色键）」。
  这样窗口悬浮在应用之上时，卡片内部仍是壁纸的磨砂玻璃质感；在桌面上则与壁纸
  无缝融合（圆角边缘预混壁纸，桌面上无锯齿）。
- 字体：MiSans（Regular/Medium/Demibold/Semibold），缺失时回退 Microsoft YaHei UI。
  倒计时用固定字距 Canvas 文本（MiSans 数字是比例宽度，直接整串绘制会每秒抖动）。
- 配色沿用暗色玻璃：文字 #F2F4F8 / 次级 #A9B1BE / 紧迫度色不变。

### 9.2 新增模块

```
ui/glass.py    壁纸读取/适配/缓存 + 玻璃卡片渲染（render_card/render_solid_card）
               + GlassBackdrop（Tk 窗口集成：refresh/schedule_refresh/bind_move）
               + WallpaperStage（截图用壁纸底窗）+ prewarm()（后台预热）
ui/fonts.py    MiSans 检测（detect(root)）/ 字体函数 font(size, weight) /
               FixedText（等宽数字倒计时，冒号按 55% 字宽排版）/ missing_hint()
ui/backdrop.py 玻璃适配层：优先 ui.glass，Pillow/壁纸不可用时退化为 Canvas 纯色圆角卡片
ui/glassui.py  Canvas 玻璃组件库：GlassButton / GlassToggle / SegmentedControl /
               FieldPill / CanvasUI（悬停·点击·拖动·滚轮分发；子控件会遮挡玻璃，
               因此视觉元素全部画在 Canvas 上）
scripts/install_misans.py   从官方下载 MiSans 并安装到当前用户（不随仓库分发字体）
```

`core/models.py` 的 DEFAULT_SETTINGS 增加 `glass_effect`（默认 True；关闭时
`GlassBackdrop(solid_mode=True)` 用纯色渐变卡片，兼容低配/读不到壁纸）。

### 9.3 约束

- 仓库**不得包含 MiSans 字体文件**：MiSans 许可禁止再分发字体副本；只允许
  `scripts/install_misans.py` 从官方下载并安装到用户本机。README 需注明版权。
- `app.py` 启动顺序：DPI aware → Tk → theme.init_scale → fonts.detect(root) →
  controller；`glass.prewarm()` 可后台预热壁纸。
- 截图模式（`--screenshot` / `--screenshot-settings` / `--screenshot-qr`）先显示
  `WallpaperStage` 再截图，保证圆角外是壁纸，产出「桌面小组件」效果图。
- 兜底：Pillow 缺失/壁纸读取失败 → `render_solid_card` 纯色圆角卡片；
  MiSans 缺失 → 雅黑；两者都不影响登录/扫描/倒计时功能。
- 玻璃刷新只在启动/拖动结束/迷你切换/壁纸变化时进行（单次 30~45ms），
  不要放进每秒 tick。

## 10. 第三阶段：最低图层 + 位置钳制 + 多 DDL 滚动（2026-11-08 追加）

用户要求：小组件永远在最低图层；放到屏幕边缘时永远完整显示；DDL 很多时鼠标滚轮可滚动。

### 10.1 最低图层（桌面小组件）

- 新增 `ui/deskwin.py`：
  - `DesktopLayerLock(root)`：给顶层窗口加 `WS_EX_TOOLWINDOW`（不进任务栏/Alt+Tab），
    子类化窗口过程拦截 `WM_WINDOWPOSCHANGING` → 强制 `hwndInsertAfter = HWND_BOTTOM`，
    拦截 `WM_MOUSEACTIVATE` 保持可点击但点击不抬升；`demote()` 兜底、`disable()` 截图时解除。
    默认 *activatable*（不加 WS_EX_NOACTIVATE）：点击可聚焦、鼠标悬停滚轮可靠。
  - `clamp_position(x, y, w, h)`：用 `SPI_GETWORKAREA`（排除任务栏）把窗口矩形完整收进工作区。
- 设置项 `layer_mode`（`core/models.py` 默认 `"desktop"`）：`desktop` = 永远在最低层；
  `topmost` = 老的浮动置顶。设置窗用分段控件切换，立即生效。
- 截图模式必须临时 `lock.disable()` + 主窗 topmost，否则壁纸舞台会盖住窗口。

### 10.2 位置永远完整可见

- 启动读位置、拖动（实时）、迷你↔正常切换、每 3 秒低频检查，全部走
  `deskwin.clamp_position()`；越界位置钳制后回写设置。屏幕/任务栏变化导致工作区
  变化时也会自动收回。

### 10.3 多 DDL 滚轮滚动

- 列表区改用独立子 Canvas（`bg=MAGIC_BG` 透明色键、`place` 在 Hero 与 footer 之间的视口），
  行绘制在子 Canvas 内并设置 `scrollregion`，天然裁剪、像素级平滑滚动。
- 鼠标滚轮在窗口任意位置生效（root/canvas/子控件 bind `<MouseWheel>`），
  支持触控板小增量；右侧绘制 macOS 风格细滚动条（内容不足一屏隐藏）；
  数据刷新后滚动量按新内容钳制/归零。
- demo 数据（`core/mock.py`）扩到 11 条，用于滚动自检（截图 `shots/ui_scroll_top.png` /
  `ui_scroll_mid.png`）。

## 11. 第四阶段：修复玻璃边缘 + 可分发包（2026-11-08 追加）

### 11.1 左上角高亮锯齿的根因与修复

- 根因不在描边抗锯齿：本机桌面使用 **Wallpaper Engine 动态壁纸**，而 `ui/glass.py`
  原实现按系统壁纸文件（SPI/COM 返回值）取图——该文件与实际显示的动态壁纸不是同一张。
  玻璃卡片四角/边缘按"旧壁纸"预混，与真实桌面错位，就出现了亮色镶边（看起来像锯齿）。
- 修复：
  1. `WallpaperBackdrop` 新增动态壁纸识别：枚举 Progman 下铺满屏幕的渲染子窗口
     （Wallpaper Engine 的 `Intermediate D3D Window` 等），`PrintWindow` 抓**真实壁纸画面**
     （不含桌面图标）作为玻璃源；抓不到才回退系统壁纸文件。静态壁纸用户仍走文件路径。
  2. 壁纸变化探测改为后台线程（60s 一次抓帧哈希/mtime），不卡 UI。
  3. 1px 亮边遮罩改为 4× 超采样后缩小（`_border_mask`），圆角描边更顺滑。
- 验证：截图放大左上角无亮色镶边；边缘与壁纸无缝。

### 11.2 打包分发（friends）

- 冻结模式适配 `core/settings.py`：`FROZEN` 时 `APP_DIR=exe 目录`，数据目录优先
  `exe 同级 data\`（不可写回退 `%LOCALAPPDATA%\ChaoxingCountdown\data`），开机自启
  命令直接指向 exe。
- `packaging/`：使用说明.txt、第三方说明与许可.txt（不含 data/、不含字体文件）。
- `scripts/build_portable.ps1`：PyInstaller 构建 `作业倒计时.exe`（onefile/windowed，
  带版本信息与图标）+ `安装MiSans字体.exe`（官方下载并按当前用户安装），组装
  `dist/作业倒计时-v1.0.0-win64/` 并打 zip；内置"禁止 data/字体文件混入"校验。
- 依赖：开发机打包需 `pyinstaller`（脚本自动安装）；运行时依赖 requests /
  pycryptodome / pillow，均由 exe 自带，朋友无需安装 Python。

### 11.3 联调中顺手修掉的两个稳定性问题

- `deskwin.work_area()` 增加合理性校验：Windows 某些瞬时状态会让
  `SPI_GETWORKAREA` 返回异常小区域，曾导致小组件每 3 秒自查时被钳到屏幕顶部。
  现在异常工作区会退回整屏。周期自查（`_ensure_on_screen`）也改为只在窗口
  **真的跑出整屏**时才钳回，不再因工作区瞬时变化挪动窗口。
- 截图模式（`--screenshot*`）临时实例不再把窗口位置/设置写回用户配置
  （`app._try_save_settings` 在截图模式禁用），避免截图测试把正在运行的小组件位置写歪。

## 12. 第五阶段：扫码登录修复 + 系统托盘（2026-11-08 追加，v1.0.1）

### 12.1 扫码登录「无法使用」根因

设置窗里「扫码登录」按钮只创建了 `GlassButton` 并绘制出来，但**漏了注册到
`CanvasUI` 点击分发器**（`self._ui.add(self.qr_btn)`），所以鼠标点击没有任何反应
（二维码弹窗/后端协议本身正常）。修复：注册按钮；并在 `tests/` 的 UI 命中模拟中
验证「点击 → QrLoginDialog 打开 → 刷新 → 取消」全链路。

同时增强扫码登录容错与可诊断性：
- 手机确认后 cookie 生效可能有延迟：`_probe_login` 重试 3 次（0.35s 间隔），并兜底
  调用 `fetch_courses()`（能拉到课程即视为登录成功），避免误报校验失败。
- 校验失败**不再删除已保存的 cookie**（可能只是瞬时失败），提示用户稍后刷新重试。
- 新增 `core/qrlog.py`：把扫码各阶段状态/错误摘要写 `data/qr_debug.log`
  （不记录密码/cookie），便于用户反馈问题时定位。

### 12.2 系统托盘（折叠到托盘）

- 新增 `ui/tray.py`：pystray + Pillow 实现托盘图标与菜单；图标使用
  `assets/app.ico`（打包时 `--add-data assets;assets`，通过 `sys._MEIPASS` 解析）。
- 主窗顶栏新增「▾」按钮 + 右键菜单「折叠到托盘」；`hide_to_tray()` / `show_from_tray()`
  处理窗口 withdraw/deiconify、重新钳制位置、重绘玻璃、重新沉底。
- 托盘菜单：显示/隐藏窗口（默认项）、立即刷新、打开设置、退出；
  折叠后扫描/倒计时继续在后台运行。
- **单实例**：`app.py` 用命名互斥量 `Local\ChaoxingCountdownWidget_v1` 防重复启动；
  第二次启动会写 `data/show.request` 信号后退出，已运行实例在 tick 中消费该信号并
  从托盘恢复窗口（折叠状态下双击桌面快捷方式即可唤起）。
- pystray 缺失时自动禁用托盘，主窗「▾」退化为普通最小化，不影响主功能。
- 版本升至 **1.0.1**；分发包：`dist/作业倒计时-v1.0.1-win64.zip`。

### 12.3 验证

- 源码 `--tray-check`：托盘创建 / 折叠 (viewable=False) / 恢复 (viewable=True) 全 PASS。
- 打包 exe `--tray-check`：同上全 PASS；打包版单实例实测（第二次启动退出码 0，
  仅保留一个实例；show.request 被消费）。
- 打包版 `--screenshot-qr`（真实模式）二维码正常显示。
- 全量 182 项测试 OK；`scripts/accept_portable.py` 对 v1.0.1 zip 全部 PASS。

## 13. 第六阶段：单文件 exe + 内置 MiSans（2026-11-08 追加，v1.1.0）

### 13.1 字体内置（无需安装）

- `ui/fonts.py` 新增 `register_bundled()`：单 exe 内置 MiSans
  Regular/Medium/Demibold/Semibold 四个字重（约 32MB），启动时用
  `gdi32.AddFontResourceExW(path, FR_PRIVATE, 0)` 注册为**当前进程私有字体**——
  不写系统字体目录、不需要管理员权限、进程退出自动释放；Tk 正常识别
  `MiSans`/`MiSans Medium`/`MiSans Demibold`/`MiSans Semibold`。
- 源码模式没有内置字体时仍回退系统已装 MiSans / 微软雅黑，不影响开发。
- 许可：字体随程序显示使用、不单独分发；托盘菜单「关于与许可」可打开内嵌许可全文。

### 13.2 单 exe 数据目录策略

- 源码运行：项目根 `data/`。
- 单 exe（冻结）默认：`%LOCALAPPDATA%\ChaoxingCountdown\data`，
  放桌面/下载目录不会在 exe 旁边生成 data 文件夹。
- 便携覆盖：exe 同级已有 `data\` 目录或 `portable.txt` 文件时用同级 `data\`
  （整体拷贝文件夹时保留登录态）。
- `app.py` 的 `DATA_DIR` 统一取自 `core.settings.DATA_DIR`（控制器/缓存/凭据同一目录）。
- 自检文件也写 DATA_DIR：`--font-check`→`font_check.txt`（含 `fonts_bundled`、
  `docs_bundled`、Tk 识别结果）、`--tray-check`→`tray_check.txt`；自检不受单实例互斥量影响。

### 13.3 单文件打包

- 新增 `scripts/build_single_exe.ps1`：从本机已装官方 MiSans（或 `assets/fonts/`）
  取 4 个字重 → 暂存 `build/fonts_stage`；打包
  `dist/作业倒计时.exe`（onefile/windowed，内嵌 `assets/` 图标、`assets/fonts/`、
  `assets/docs/` 使用说明与第三方许可；约 42.7MB）。
- 托盘菜单新增「使用说明 / 关于与许可」，直接打开 exe 内嵌文档（`_MEIPASS/assets/docs`）。
- 删除旧的分发文件夹/zip/独立字体安装器流程；`scripts/build_portable.ps1`
  仅作历史保留（不再作为交付方式）。

### 13.4 验证

- 干净空目录单独复制 exe：`--font-check` → 内置 4/4 注册、Tk 识别 MiSans、docs_bundled 全 true；
  `--tray-check` 三行 PASS；exe 旁不产生 data/ttf/dll。
- 便携覆盖：预建 exe 同级 `data\` → 自检/设置写入该目录。
- 单实例、托盘折叠/恢复、主窗 475×700 / 设置窗 525×725 截图、真实二维码、
  FileVersion 1.1.0 + 图标：均 PASS；全量 **187 项测试 OK**。

## 14. 第七阶段：三创赛官网 + 下载/安装/活跃统计（2026-12-24 追加，v1.2.0）

### 14.1 目标与初始选型（EdgeOne；最终改为 Cloudflare，见 14.5）

用户参加三创赛（校赛，1 个月内），需要真实、可公开核验的**下载量、安装量、独立用户、活跃与渠道来源**。
实测本机网络：github.com 可访问，但 GitHub Pages / GitHub Release 资源 / workers.dev / vercel.app 均超时；
gitee.com、腾讯云、EdgeOne（`*.edgeone.site`）可访问。因此：

- **GitHub 公开仓库**：源码、文档、证据链（不承载落地页与文件下载）；
- **腾讯云 EdgeOne Pages（免费版）**：托管官网 `site/`、下载文件 `site/downloads/` + EdgeOne Pages Functions（`functions/api/`）+ KV；
- **Windows 客户端**：`core/telemetry.py` + `ui/consent_dialog.py`，首次启动弹一次匿名统计说明，默认开启、可关闭；
- **Android**：现有 APK 0.2.0 计入下载量；安装/活跃需按 `growth/android/INTEGRATION.md` 接入 `Telemetry.kt` 后重打 APK。

### 14.2 统计设计（事件键，不读改写）

- 全部事件以「键」写入 KV（键仅字母/数字/下划线），**不做 read-modify-write 计数器**，避免并发丢数；
- 下载：`d_<日期>_<平台>_<渠道>_<IP+UA+日哈希>`（按日去重）+ `r_..._<随机>`（请求数）；
- 安装：`i_<平台>_<安装ID哈希>`（value 存版本/渠道/时间）；活跃：`a_<日期>_<平台>_<安装ID哈希>`；
- 访问：`v_<日期>_<渠道>_<IP+UA+日哈希>`；聚合结果缓存 `z_stats_cache` 25 秒；
- 不存原始 IP / UA / 安装 ID；哈希加盐（`STATS_SALT`）；公开 `/api/stats`（JSON，可核验）、`/stats.html`（看板，导出 CSV）、`/privacy.html`。
- 下载/访问去重哈希使用 `request.eo.clientIp`（取不到时回退请求头），盐在服务端环境变量。

### 14.3 客户端匿名统计

- `core/telemetry.py`：随机安装 ID（32 hex）与 `data/telemetry.json` 状态；install 每安装只成功一次、active 每天最多一次；
  失败下次重试；`report_async` 后台线程；`--telemetry-check` 只输出配置、不联网；配置来自内嵌 `assets/analytics.json`
  （`landing_url` / `telemetry_url` / `privacy_url`；环境变量可覆盖，供测试）。
- `ui/consent_dialog.py`：首次启动 450ms 后弹一次「匿名使用统计说明」，三按钮（查看隐私说明 / 暂不开启 / 同意并开启）；
  同意→`consent=granted` + `telemetry_enabled=True` 并立即上报；拒绝→`consent=declined`、`telemetry_enabled=False`；
  之后不再弹；设置窗「其他」新增「匿名使用统计」开关；托盘菜单新增「打开官网 / 下载页」。
- 修复：windowed 打包版 `sys.stdout/stderr` 可能为空 → `app.py` 启动时把空 stdout/stderr 指到 `data/app.log`；
  同意弹窗打开失败写 `data/consent_error.log` 并安全降级（不依赖 `print(file=None)`）。

### 14.4 验证

- Python：**197 tests OK**（新增 `tests/test_telemetry.py` 10 项：同意/开关/去重/失败重试/异步/配置/自检不发送）；
- Node：`node --test growth/tools/test_analytics.mjs` 8/8（下载去重、安装去重、活跃/访问、聚合、缓存、分页、KV 缺失、盐值）；
- 打包验收：`accept_portable.py` 55/55 PASS（v1.2.0 exe；字体/托盘/截图/版本/便携目录）；
- 端到端：源码 & 打包 exe 首启弹同意 → 点击同意 → 本地 mock `/api/stats` 安装/活跃 +1；
  `--telemetry-check` 在内嵌 `landing_url` 时 `configured=true`（修复 analytics.json BOM 读取）；
- 本地预览：`growth/tools/mock_server.mjs` + headless Edge 截图（桌面/手机）；官网文案/看板/隐私页见 `site/`；
  部署与运营手册见 `growth/README.md` 与 `docs/三创赛数据统计与宣传方案.md`。

### 14.5 最终部署：Cloudflare Pages（2026-12-25 切换）

EdgeOne 试用版虽然完成了 `kv_bound`/`/api/stats`/下载跳转本地验证，但在中国大陆网络下存在两个硬限制：
（1）免费版单文件 25MiB，内嵌 MiSans 的 exe 42.7MB 无法随站点上传（APK 8MB 成功）；
（2）默认项目域名在中国大陆网络必须用 3 小时有效的预览链接（否则 401），稳定访问需自定义域名 + ICP 备案。
参赛周期内改用 **Cloudflare Pages**：

- 静态站点 `site/` → Cloudflare Pages 项目 `chaoxing-countdown` → <https://chaoxing-countdown.pages.dev>（无需域名/备案，`*.pages.dev` 在本机网络可访问）；
- 统计函数 `functions/api/*.js` → Cloudflare Pages Functions；KV 命名空间 `chaoxing-stats`，绑定变量 `my_kv`；`STATS_SALT` 写入项目变量；
- Windows exe 仍存于 GitHub 公开仓库（`site/downloads/chaoxing-countdown-win64.exe`），`/api/dl` 计数后 302 到 `/api/exe`，由 `functions/api/exe.js` 从 GitHub raw **流式代理**（固定到 commit，避免 raw 缓存旧包）；APK 8MB 仍随站点；
- 兼容改动：`_lib.js` 同时支持 EdgeOne KV 的 `{key}/complete` 与 Cloudflare KV 的 `{name}/list_complete`；客户端 IP 优先 `CF-Connecting-IP`；`WIN_DOWNLOAD_URL` 环境变量覆盖下载目标；
- 部署：`scripts/build_cf_bundle.py` 生成 `cf/`（忽略）+ Wrangler 4.158.0 `wrangler pages deploy`；不使用自建服务器；
- 验证：Python 197 项测试、Node 10 项测试（新增 Cloudflare KV 分页、`WIN_DOWNLOAD_URL`、`CF-Connecting-IP` 用例）；
  `/api/health` 显示 `kv_bound:true`、`custom_salt:true`；`/api/exe` 下载 SHA256 与 `config.js` 一致；最终 exe 首启同意弹窗 → 生产安装/活跃 +1；测试数据已清空；
- 安全：使用项目专用 User API Token（`cfut_…`）进行部署，Global API Key 只用于创建该 Token；本地凭证全部 `.gitignore`；建议赛后在控制台轮换/删除。

EdgeOne 相关代码与部署脚本保留作备用方案，不再作为主方案。
