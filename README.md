# 作业倒计时

> Windows 桌面小组件 · 学习通未交作业截止时间倒计时 · **只读查询，不代做、不提交任何内容**

一个常驻桌面的 **macOS 风格小组件**：读取你学习通账号下「加入的课程 → 未提交作业 → 截止时间」，
按截止先后排序实时倒计时；**壁纸毛玻璃**卡片、MiSans 字体、临期变色提醒，点一下即可在浏览器打开作业详情。

- 毛玻璃小组件：截取窗口所在位置的桌面壁纸 → 高斯模糊 + 深色着色 + 大圆角，四角透明，像一块悬浮的磨砂玻璃
- MiSans 中文字体：**单文件 exe 已内置**（进程私有注册，无需安装；加载失败自动回退微软雅黑）
- 「最近截止」Hero 大倒计时 + 其余作业列表；临期红/橙/黄/蓝分级
- 迷你模式（380×96）、**窗口层级（桌面层 / 置顶）**、**折叠到系统托盘**、单实例（重复启动会唤起已有窗口）、开机自启、位置记忆、多 DDL 平滑滚动、悬停显示操作按钮
- 登录支持**账号密码**与**学习通 App 扫码**两种方式；只读、不上传
- **单文件 exe 交付**（v1.2.0）：双击即用，内置字体/图标/使用说明，无需安装 Python

![主界面](shots/ui_demo.png)

![迷你模式](shots/ui_mini.png)

![设置窗](shots/ui_settings.png)

![扫码登录](shots/ui_qr.png)

> 以上为演示模式截图（`--demo`，数据为假）。截图由 UI 自检参数生成，
> 其中包含程序自动铺的「壁纸背景层」，用于呈现真实桌面小组件观感。
> `shots/ui_demo.png` / `ui_mini.png` / `ui_settings.png` / `ui_qr.png`；
> e2e 测试会另外生成 `shots/qa_demo.png` / `qa_mini.png` / `qa_settings.png` / `qa_qr.png` / `qa_demo_solid.png`。

---

## 目录

- [环境与首次启动](#环境与首次启动)
- [外观：macOS 风格小组件与毛玻璃](#外观macos-风格小组件与毛玻璃)
- [字体：MiSans（已内置）](#字体misans已内置)
- [首次使用：登录学习通](#首次使用登录学习通)
- [日常使用：窗口层级 / 滚动 / 刷新 / 开机自启 / 迷你模式](#日常使用窗口层级--滚动--刷新--开机自启--迷你模式)
- [只读与隐私说明](#只读与隐私说明)
- [常见问题](#常见问题)
- [文件结构](#文件结构)
- [开发与自检（测试 / 图标 / 快捷方式）](#开发与自检测试--图标--快捷方式)
- [打包与分发（给朋友用）](#打包与分发给朋友用)
- [卸载](#卸载)
- [第三方代码声明](#第三方代码声明)

---

## 环境与首次启动

### 环境要求

**普通用户（单文件 exe，推荐）**

| 项目 | 要求 |
| --- | --- |
| 系统 | Windows 10（2004 及以上）/ Windows 11，64 位 |
| 安装 | **无** —— 单个 `作业倒计时.exe` 双击即用，自带 Python 运行时、图标、MiSans 字体与说明文档 |
| 网络 | 能访问学习通（`chaoxing.com` 相关域名） |
| 显示 | 已做 DPI 感知，125% / 150% 缩放不会发虚 |

> 单文件 exe 详见[打包与分发（给朋友用）](#打包与分发给朋友用)；**无需安装 Python、无需配套文件夹。**

**源码 / 开发模式（改代码、跑测试用）**

| 项目 | 要求 |
| --- | --- |
| Python | 3.12，项目自带虚拟环境 `D:\chaoxing\.venv`，无需另外安装 Python |
| 依赖 | `requests`、`pycryptodome`、`pillow`、`pystray`（托盘）——均已预装在 `.venv` |
| 字体 | 优先使用系统已安装的 MiSans；没有则回退微软雅黑（可运行 `scripts\install_misans.py` 安装） |

> 源码模式路径固定为 `D:\chaoxing`（启动器、桌面快捷方式里写的是绝对路径）。
> 如需换目录，请同时改 `启动作业倒计时.vbs` / `.bat` / `scripts\make_shortcut.ps1` 中的路径，
> 并重新运行快捷方式脚本；`.venv` 建议重建。

### 第一次启动

**单文件 exe（普通用户）**

1. 双击 `作业倒计时.exe`（单文件版首次启动需几秒自解压，属正常）。
2. 出现「Windows 已保护你的电脑」（SmartScreen）时：点「更多信息」→「仍要运行」。
3. 首次启动会自动弹出设置窗：登录学习通（推荐扫码：手机学习通 App 扫一扫）。
4. 悬停右上角可见按钮：⟳ 刷新 / ⚙ 设置 / ▾ 折叠到托盘 / ▢ 迷你 / ✕ 退出；
   托盘图标右键可打开「使用说明 / 关于与许可 / 退出作业倒计时」。

> 演示模式：`作业倒计时.exe --demo`；
> 生成截图：`作业倒计时.exe --demo --screenshot out.png`（相对路径按 exe 所在目录解析）。

**源码模式（开发/自检）**

1. **双击桌面快捷方式「作业倒计时」**（推荐）；没有快捷方式就双击 `D:\chaoxing\启动作业倒计时.vbs`，
   或用命令重建：
   ```bat
   powershell -NoProfile -ExecutionPolicy Bypass -File D:\chaoxing\scripts\make_shortcut.ps1
   ```
2. **命令行 / bat 兜底**（等价，出错时能看到控制台信息）：
   ```bat
   D:\chaoxing\启动作业倒计时.bat
   ```
3. 手动指定解释器（调试时用，会保留控制台窗口）：
   ```bat
   D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\app.py
   ```
   无窗口方式：`D:\chaoxing\.venv\Scripts\pythonw.exe D:\chaoxing\app.py`

启动后小组件出现在桌面（首次运行会自动弹出设置窗引导登录）。
不想登录也可以先勾选设置里的**演示模式**，用假数据体验界面。

> 源码模式自检：`python app.py --demo`；
> 生成界面截图：`python app.py --demo --screenshot shots/ui_demo.png`（等待约 2.5 秒渲染后截图并退出）。

---

## 外观：macOS 风格小组件与毛玻璃

### 它是什么效果

主窗、设置窗、扫码窗都是**无边框圆角卡片**，卡片内部是「当前壁纸的模糊影像」：
悬浮在桌面上时，透过卡片能看到模糊、略提亮、偏深色的壁纸，四角完全透明（能看到下面的桌面），
左上角有一层柔和白色高光，边缘有一圈 1px 亮边——就是 macOS 桌面小组件的磨砂玻璃质感。

![关闭毛玻璃后的纯色卡片](shots/qa_demo_solid.png)

*上图：设置里关闭「毛玻璃效果」（或 `--no-glass`）时的纯色兜底卡片，功能完全一致。*

### 原理（一句话版）

1. 读取当前桌面壁纸文件 → 按 Windows 的壁纸适配方式（填充/适应/拉伸/平铺/居中）铺满主屏幕；
2. 截取「窗口在屏幕上的位置」对应的壁纸区域 → 高斯模糊 → 深色着色 + 左上高光 + 1px 亮边；
3. 用大圆角（24~28 逻辑像素）遮罩裁出卡片，边缘与壁纸原图做抗锯齿预混；
4. 窗口用 Tk 的 `-transparentcolor` 色键把卡片外的区域变透明。

> 为什么不用系统亚克力？Windows 系统亚克力只能给矩形窗口做固定 ~8px 圆角，无法实现
> macOS 小组件这种大圆角 + 自定义高光/描边；壁纸模糊方案可以完全控制视觉，且桌面场景观感一致。
> 渲染一张 380×560 卡片约 20~40ms，只在启动 / 拖动结束 / 壁纸变化 / 迷你切换时重绘。

### 玻璃开关与性能

- 设置 →「外观」→ **毛玻璃效果**（默认开启）。关掉后立即切换为纯色卡片，功能不变。
- 低配电脑/远程桌面/觉得模糊重绘浪费 CPU：关闭毛玻璃即可；也可用启动参数强制纯色：
  ```bat
  D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\app.py --no-glass
  ```
- **自动兜底**：Pillow 不可用、读不到壁纸（纯色桌面/权限问题）时，自动退化为纯色圆角卡片，
  不会崩溃也不影响使用。
- 窗口每次拖动结束后会按新位置重绘玻璃；更换壁纸后重新启动程序即可更新模糊内容。

### 与截图/录屏工具的小提示

- 窗口四角是用 Tk 透明色键（`#010203`）挖空的：正常显示时四角透明、可点到桌面；
  个别老旧截图/录屏工具可能把透明区域显示为黑色或把壁纸层拍成实心，属工具差异。
- 程序自带截图模式（`--screenshot`）会自动在窗口下铺一层真实壁纸，因此 README 截图能看到完整桌面小组件效果。

### 版式速览

- 主窗逻辑尺寸 **380×560**：顶部标题 + 日期；「最近截止」Hero（课程/标题/大倒计时/截止行）；
  下方其余待交作业列表；底部「待交 N 个 · 最近 …｜更新于 …」。
- 迷你模式逻辑尺寸 **380×96**：状态点 + 最近截止 + 课程/作业名 + 大倒计时。
- 设置窗 **420×580**、扫码窗 **360×480**。
- 悬停窗口时右上角浮现 ⟳ 刷新 / ⚙ 设置 / ▾ 折叠到托盘 / ▢ 迷你 / ✕ 退出。
- 颜色：已过期灰、6 小时内红、24 小时内橙、3 天内黄、3 天以上蓝、截止未知灰。

---

## 字体：MiSans（已内置）

界面使用 **MiSans**（小米出品的中文字体）。**单文件 exe / 分发包已内置 4 个字重**
（Regular / Medium / Demibold / Semibold，约 32 MB），启动时以「进程私有字体」方式
（`AddFontResourceExW` + `FR_PRIVATE`）注册给本程序使用：

- **无需安装到系统**、不需要管理员权限、不写系统字体目录与注册表，程序退出即释放；
- 别人电脑没有 MiSans 也能正常显示；
- 万一内置字体加载失败，会自动回退「微软雅黑」，功能不受影响。

**源码模式（开发 / 自测）**：程序优先使用系统已安装的 MiSans，没有则回退微软雅黑；
想在本机安装 MiSans，可运行脚本从官方下载并按「当前用户」安装：

```bat
rem 下载并安装（默认只装界面需要的 5 个中文 TTF，约 27 MB）
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\install_misans.py

rem 只检查是否已安装（不联网）
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\install_misans.py --check

rem 强制重新下载安装 / 卸载 / 用本地官方 zip 安装
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\install_misans.py --force
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\install_misans.py --uninstall
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\install_misans.py --zip C:\Users\你\Downloads\MiSans.zip
```

说明：

- 脚本安装 5 个字重（含 Bold）；单 exe 内置其中界面用到的 4 个，字体已内置、**用户不需要跑安装器**。
- 下载优化：官方整包约 227 MB（含全部语言），脚本用 **HTTP Range + zip 中央目录**只取需要的 TTF
  （实际下载约 27 MB）；服务器不支持 Range 时自动回退整包下载（带进度条），
  缓存在 `%TEMP%\chaoxing_misans_cache`，重复运行不再重复下载。
- 安装位置：`%LOCALAPPDATA%\Microsoft\Windows\Fonts\`，并在
  `HKCU\Software\Microsoft\Windows NT\CurrentVersion\Fonts` 写入字体注册项，
  广播 `WM_FONTCHANGE`。**不需要管理员权限**，也不写系统目录。
- **许可提示**：MiSans 版权归 **小米（Xiaomi）** 所有，可免费商用，但须遵守官方 MiSans 许可协议；
  单文件 exe 中内置的字体**仅用于本程序界面显示、不单独分发字体文件**；
  `scripts/install_misans.py` 只从官方地址（<https://hyperos.mi.com/font/>）下载安装；
  本仓库**不包含任何 MiSans 字体文件**。

---

## 首次使用：登录学习通

登录方式有两种：**账号密码登录** 和 **扫码登录**（推荐忘记密码 / 密码登录被风控 / 学校统一认证时使用）。
两种方式都只在本地保存登录 cookie（扫码方式不保存密码）。

### 方式一：账号密码登录

1. 点右上角 **⚙ 设置**（首次启动会自动弹出设置窗）。
2. 在「账号」区填写：
   - **手机号 / 学号**：学习通登录账号（一般是手机号；学校统一认证的用学号）
   - **密码**：学习通登录密码（注意不是手机号的服务密码，也不是学校教务系统密码）
3. 点 **「登录并验证」**。成功后会显示「已登录 · 姓名」，关闭设置窗并自动扫描一次。
4. 凭据在本机用 **Windows DPAPI（当前用户）加密**后保存到数据目录下的 `credentials.bin`
   （默认 `%LOCALAPPDATA%\ChaoxingCountdown\data`，便携模式为 exe 同级 `data\`），
   只有当前 Windows 用户能解密；**不会上传到任何服务器**。

### 方式二：扫码登录

1. 打开 **⚙ 设置** →「账号」区，点 **「扫码登录」**（与密码登录同一区域）。
2. 设置窗里会出现二维码（约 **150 秒**内有效）；打开手机上的**学习通 App**，
   用「扫一扫」扫描二维码。
3. 扫到后界面会提示「已扫描，请在手机上确认登录」；在手机上点 **确认登录**。
   客户端提示「登录成功」后会自动关闭设置窗并扫描一次。
4. 二维码过期（或手机端取消）时会有对应提示，点二维码下方的 **「刷新二维码」**
   重新获取，再扫一次即可。
5. 扫码登录的隐私：**只把登录 cookie 保存到本机 `data\` 目录，不保存账号密码**；
   cookie 仅用于本机查询，不上传、不共享。想清除登录状态可在设置里「退出登录」。

> 适用场景：忘记学习通密码；密码登录反复触发风控/验证码；学校统一认证账号不便直接输密码；
> 只想临时用一次、不想在本机保存密码。

### 登录失败常见原因

| 提示 / 现象 | 可能原因 | 处理 |
| --- | --- | --- |
| 账号或密码错误 | 账号/密码不对，或用了手机服务密码 | 在浏览器登录一次学习通确认密码；或改用**扫码登录** |
| 需要验证码 / 滑块 / 安全校验 | 学习通风控要求人机验证 | 在浏览器完成一次登录/验证后回客户端重试；或改用**扫码登录** |
| 二维码已过期 / 扫不出来 | 超过约 150 秒有效期，或屏幕缩放导致显示异常 | 点「刷新二维码」重新扫码；确认手机学习通 App 为最新版 |
| 手机扫码后没反应 / 确认失败 | 手机端未点「确认」，或网络不同步 | 在手机上点确认后等待 2~3 秒；超时则刷新二维码重扫 |
| 网络错误 / 超时 / 连不上 | 校园网、代理、DNS 限制 | 换网络（如手机热点）重试；确认浏览器能打开学习通 |
| 服务器返回乱码或「未知错误」 | 学习通接口偶发异常（响应可能是 GBK） | 稍等几分钟再试；频繁失败会被风控 |
| 页面提示 9010 / antispider | 请求被学习通风控拦截 | 停止频繁刷新，等待 10~30 分钟；期间用浏览器正常访问，勿用脚本反复请求 |
| 账号被锁定 | 短时间内密码错误次数过多 | 按学习通提示在网页端解锁 / 找回密码 |

> 说明：客户端只做「登录（账号密码或扫码）+ 只读查询」。若学习通强制要求短信验证码/图形验证码，
> 客户端无法替你完成验证，请先在浏览器登录解除风控后再重试，或改用扫码登录。

---

## 日常使用：窗口层级 / 滚动 / 刷新 / 开机自启 / 迷你模式

### 窗口层级：桌面层（默认）与置顶

小组件像 macOS 桌面小组件一样，支持两种窗口层级：

- **桌面层（默认）**：窗口永远沉在**所有普通窗口之下**、桌面图标之上；
  点击它不会激活/抬升，切到浏览器或编辑器时会被自然盖住——**这是桌面小组件的正常行为，不是 bug**。
- **置顶**：始终浮在其他窗口上方，适合边干活边盯截止时间。

在 **⚙ 设置 →「外观」→ 窗口层级** 里切换「桌面层 / 置顶」，保存后立即生效并记住选择。

### 折叠到系统托盘

- 鼠标移到窗口右上角 → 点「▾」按钮即可把小组件**折叠到系统托盘**；扫描和倒计时在后台继续。
- 单击（或双击）托盘图标可快速显示/隐藏窗口；右键托盘图标可「立即刷新 / 打开设置 / 退出」。
- 如果托盘图标被 Windows 收进任务栏的「^」溢出区，可在任务栏设置里把它设为常显。
- 程序是单实例的：窗口折叠后再次双击桌面快捷方式，会自动把已有窗口唤出来，而不是开第二个。
- 「✕」仍是退出程序；只想隐藏请用「▾」或右键菜单的「折叠到托盘」。

![顶栏按钮：⟳ 刷新 / ⚙ 设置 / ▾ 折叠到托盘 / ▢ 迷你 / ✕ 退出](shots/ui_header_buttons.png)

> 旧版本的「窗口置顶」勾选项已由「窗口层级」替代（`settings.json` 里的 `always_on_top`
> 仅为兼容旧配置保留，新配置使用 `layer_mode`）。

### 位置永远完整显示

- 拖动到屏幕 / 任务栏边缘时窗口会**贴边停住**，不会只露出一半；
- 窗口位置会记忆；如果上次保存的位置超出当前工作区（改了分辨率、任务栏移位、缩放变化等），
  下次启动会自动收回到可见区域内；
- 主窗口、设置窗、扫码窗都遵守同一规则，标题栏与底部信息不会被裁掉。

### 多 DDL 滚动

作业多的时候列表可以滚动（demo 模式有 **11 条**作业可体验）：

- **鼠标滚轮**：在窗口内任意位置滚动即可浏览，像素级平滑滚动（带缓动动画），滚到顶/底自动停住；
- **右侧细滚动条**：macOS 风格圆角小条，随滚动实时移动；内容不满一屏时自动隐藏
  （当前版本为位置指示，不支持拖动，请用滚轮/触控板滚动）；
- Hero（最近截止）与底部栏固定，只有中间列表滚动；
- **迷你模式不滚动**：迷你条只显示最近的一条作业。

![列表顶部](shots/ui_scroll_top.png)

![滚动后](shots/ui_scroll_mid.png)

> 两张截图均为演示数据（11 条作业）：上图为列表顶部（从「大学英语」开始）；
> 下图滚轮下滚后，列表从「计算机网络」继续显示，前两条已滚出视野，右侧滚动条位置随之下移。

### 刷新

- 悬停窗口后点右上角 **⟳** 手动刷新；扫描中不会重复触发。
- 自动刷新间隔在 **⚙ 设置** 里选：5 / 10 / 15 / 30 / 60 分钟（默认 **30 分钟**）。
- 关闭后重新打开会显示上次缓存结果并自动刷新一次，不会每次启动都长时间扫描。
- 底部会显示「更新于 今天 14:14」这样的相对时间。

### 拖动与位置记忆

- 按住卡片空白处拖动窗口，松开后重绘玻璃并记住位置，下次启动原地出现（见上方「位置永远完整显示」）。

### 迷你模式

- 点右上角 **▢（迷你）** 切换到迷你条（380×96）：状态点 + 最近截止 + 作业名 + 倒计时。
- 再点一次（或点击迷你条）恢复完整列表。

### 开机自启

- 设置里勾选 **「开机自启」**：登录 Windows 后自动启动小组件。
  实现方式：写当前用户注册表启动项
  `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`（单文件 exe 版值为 exe 自身绝对路径；
  源码模式为 pythonw + app.py），不写系统目录；取消勾选会删除该项。
- 卸载前请先取消。

### 点击卡片

- 用默认浏览器打开该作业的学习通详情页，可直接去作答/查看要求。

### 排序与颜色

- 按截止时间排序：**未来（近→远）→ 已过期 → 截止未知**。
- 紧迫度色：已过期灰、6 小时内红、24 小时内橙、3 天内黄、3 天以上蓝、截止未知灰。
- 作业标题过长会省略；悬停行会显示「↗」提示可点击。

---

## 只读与隐私说明

**只读**

- 客户端只调用学习通的**查询类接口**（课程列表、作业列表、作业详情等 GET 请求），
  不提交作业、不答题、不修改任何学习通数据，也不代替你在网页上点击。
- 遇到限流/风控时只提示原因，不会反复重试轰炸接口；扫描有请求间隔与数量上限（保护账号）。

**本地数据**

- 运行时数据保存在本机数据目录：
  - 单 exe（默认）：`%LOCALAPPDATA%\ChaoxingCountdown\data`；
  - 单 exe（便携模式，exe 同级有 `data\` 或 `portable.txt`）：exe 同级 `data\`；
  - 源码模式：项目根 `data\`。
- 数据内容：
  - `credentials.bin`：**账号密码登录**时保存的账号密码，**Windows DPAPI 加密**
    （绑定当前 Windows 用户，换用户/换电脑无法解密）；**扫码登录不保存密码**；
  - 登录 cookie（`session_cookies.json`）与 `profile.json`（姓名/学校等资料缓存）；仅本机使用；
  - `settings.json`（设置）、`scan_cache.json`（上次扫描结果缓存）；
- 数据目录请勿手工改；想彻底清除登录状态：设置里「退出登录」或退出程序后删除数据目录。

**壁纸与字体**

- 毛玻璃效果只在本机**读取**当前桌面壁纸文件并做模糊处理，**不保存、不上传**任何屏幕/壁纸内容。
- 程序不截屏、不录屏；只有你显式使用 `--screenshot` 自检参数时才会截图。
- 单 exe 已内置 MiSans 字体（仅用于界面显示、进程私有注册，不写系统字体目录/注册表）；
  源码模式的安装脚本只从官方地址下载安装，不随程序上传/分发。

**不会上传**

- 没有遥测、没有统计上报，不上传账号/密码/cookie/作业数据/壁纸；
- 唯一的网络通信对象是学习通自己的域名（查询与登录用）；
  源码模式安装 MiSans 字体时会访问小米官方下载地址；
- 断网时程序不崩溃，只提示刷新失败，仍显示上次缓存。

**安全提醒**

- 请从可信来源获取本项目，不要使用他人打包的、被改过的版本（可能夹带凭据上传）。
- 本项目不提供任何“代刷/代考/自动提交”功能，仅用于提醒时间。

---

## 常见问题

### 1. 提示“9010”或 antispider 风控怎么办？

学习通对短时间内大量请求有风控。处理：

1. 先停止刷新，等 10~30 分钟；
2. 用浏览器正常登录学习通网页，浏览一下课程/作业页面（完成可能的人机验证）；
3. 回到小组件点 ⟳ 或重新登录；
4. **调大自动刷新间隔**（如 60 分钟），不要频繁手动刷新；
5. 切换网络（手机热点）有时能立刻恢复。

### 2. 登录时要求验证码 / 滑块？

客户端仅支持账号密码登录 + 扫码登录。密码登录被要求验证码时，请先在浏览器完成登录与验证，
或直接改用**扫码登录**。若长期要求验证码，说明该账号/网络被风控，建议改用浏览器查询。

### 3. 毛玻璃看起来不对：四角发黑 / 卡片里是纯色 / 壁纸没有模糊？

- 四角发黑：个别截图/录屏工具不识别 Tk 透明色键，属工具差异，正常屏幕显示是透明的；
- 卡片是纯色：说明壁纸读取失败（纯色壁纸、壁纸文件被移动/加密）或 Pillow 缺失，程序已自动兜底；
  换一张普通图片壁纸后重启程序即可；
- 窗口在副屏/跨屏时，模糊内容来自主屏壁纸对应位置（当前实现按主显示器适配壁纸）；
- 壁纸是「幻灯片」时，程序启动时读取的是当时那张图，换图后重启程序更新。

### 4. 毛玻璃卡顿 / 占 CPU / 远程桌面里很慢？

毛玻璃每次重绘约 20~40ms，且只在必要时重绘；若仍觉得慢：
设置 →「外观」→ 关闭**毛玻璃效果**（切换为纯色卡片，几乎零开销），
或使用 `--no-glass` 启动参数。低配/远程桌面环境建议关闭。

### 5. 字体不是 MiSans / 字体没生效？

- **单文件 exe 已内置 MiSans**：启动时自动进程私有注册，不需要安装；如果显示成微软雅黑，
  说明内置字体加载失败（极少数受限环境），功能不受影响；
- 可用隐藏自检排查：`作业倒计时.exe --font-check`，然后看数据目录下 `font_check.txt`
  里的 `fonts_bundled.registered` 与 `tk_families_has_misans`；
- **源码模式**才需要系统字体：可运行 `python scripts\install_misans.py --check` 看是否已装，
  安装后重启程序；系统全局生效可能需要注销或重启 Windows。

### 6. 同一门课出现了多条 / 多班同课怎么办？

学习通里同一门课可能有多个教学班（不同 `clazzid`），它们各自有独立的作业与截止时间。
客户端按课程+班级分别读取，因此课程名相同也会分别显示；请以**截止时间最近**的那条为准。
如果某条作业在网页上实际已完成但这里仍显示，点开卡片去详情页确认状态后刷新即可。

### 7. 为什么有的作业显示“截止未知”？

学习通部分作业（尤其旧版页面、随堂练习、章节测验）的详情页没有「作答时间」字段，
只能知道有未交作业、拿不到截止时间，于是显示**截止未知**并排在列表最后。
点开卡片到网页即可看到具体截止时间（若页面有）；本程序不做猜测。

### 8. 显示“暂无待交作业”但网页上明明有作业？

- 只统计**未提交**的作业：已完成、已提交、待批阅/已批阅的不再倒计时；
- 只统计「加入的课程」（courseType=1），旁听/未加入的课程不扫；
- 作业列表接口有分页/缓存，学习通刚发布的新作业可能延迟，点 ⟳ 手动刷新一次；
- 如果刷新失败，注意窗口顶部的错误提示条（可看出是哪个课程拉取失败）。

### 9. 小组件不见了 / 双击 exe（或快捷方式）没反应？

**单文件 exe 版：**

- 可能被折叠进了系统托盘：看任务栏右下角「^」溢出区，单击/双击托盘图标即可显示；
- 程序是**单实例**的：如果已经有实例在运行，再次双击 exe 只会把旧窗口唤出来（不会开第二个），
  此时看托盘图标是否在；
- 检查任务管理器里是否有「作业倒计时.exe」进程，结束它后重新双击；
- 先在设置里关掉「开机自启」再排查。

**源码模式：**

- 检查任务管理器里是否有 `pythonw.exe` 进程；先在设置里关掉「开机自启」再试；
- 直接双击 `D:\chaoxing\启动作业倒计时.vbs`，若有路径缺失会弹窗提示缺哪个文件；
- 用 `D:\chaoxing\启动作业倒计时.bat` 启动，可在控制台看到具体错误；
- 确认 `.venv\Scripts\pythonw.exe` 与 `app.py` 都存在（见[文件结构](#文件结构)）。

### 10. 电脑缩放 125%/150% 时字发虚或窗口位置偏？

程序启动时已声明 DPI 感知；若仍有异常，重启程序即可。截图工具（`capture_window.py`）也已做 DPI 感知。

### 11. 桌面层小组件会不会挡住桌面图标 / 被其他窗口挡住？

- **桌面层（默认）**：小组件位于**桌面图标之上、所有普通窗口之下**。它会盖住自己所在位置的那几个图标；
  把小组件拖到不常放图标的区域，或切到**迷你模式**即可（迷你条只占很小一块）。
- **被其他窗口挡住是设计如此**（macOS 桌面小组件同理），不是窗口失灵；
  需要一直看得见时，到 **设置 → 外观 → 窗口层级** 切换为「置顶」。

### 12. 滚轮滚不动 / 滚动没反应？

1. 鼠标指针要在**小组件窗口内**（滚轮事件只发给鼠标下方的窗口；列表区任意位置都可以）；
2. 列表只有一两条、或处于**迷你模式**时本来就不滚动（正常）；
3. 部分远程桌面 / 虚拟机 / 鼠标驱动会把滚轮映射成其他按键，先在本机测试；
4. Windows 设置 → 蓝牙和其他设备 → 鼠标 →「滚动非活动窗口」不影响本程序；
5. 页面顶部/底部还有内容时右侧会显示一条细滚动条，可确认是否还有更多；用滚轮继续滚即可；
6. 仍不行就临时切到「置顶」层级再试（排除被别的窗口抢焦点）。

### 13. 改了任务栏 / 分辨率 / 缩放后小组件位置不对？

程序会在启动与显示时用**当前屏幕工作区**校正窗口位置：窗口比工作区大时贴边、越界时自动收回。
因此改任务栏位置、分辨率或缩放后，重启小组件（或从迷你模式切回）即可回到可见区域。

### 14. 数据存在哪？怎么做成绿色便携版？

- **默认**：`%LOCALAPPDATA%\ChaoxingCountdown\data`（exe 放哪都不会在旁边生成 data）；
- **绿色便携**：在 exe 同级手动建一个 `data\` 文件夹（或放一个空的 `portable.txt`），
  程序会优先用它；把 exe + data 一起拷到 U 盘/别的电脑即可保留登录态；
- 发 exe 给朋友前不要连带自己的 `data\`（含登录态）。

### 15. 首次运行被杀毒软件 / SmartScreen 拦截？

- SmartScreen：点「更多信息 → 仍要运行」；
- 杀毒软件误报：把 exe 加入信任/白名单（PyInstaller 单文件程序较常见）；
- 本程序只联网访问学习通域名，不上传任何数据。

### 16. 会影响我正常用学习通吗？

不会。客户端只是用你的账号做只读查询；不修改数据、不提交作业。
但**频繁刷新可能触发风控导致网页端短时间需要验证**，建议保持默认 30 分钟刷新间隔。

---

## 文件结构

```
D:\chaoxing\
  app.py                      # 程序入口（小组件；--demo/--mini/--screenshot*/--no-glass；隐藏 --font-check/--tray-check 自检）
  README.md                   # 本文档
  requirements.txt            # 依赖清单（requests/pycryptodome/pillow/pystray，均为运行时）
  启动作业倒计时.vbs           # 源码模式的无窗口启动器（快捷方式指向它）
  启动作业倒计时.bat           # 源码模式的控制台兜底启动器
  assets\
    app.ico                   # 应用图标（macOS 风格 squircle，多尺寸 16~256）
  core\                       # 核心：数据契约 / 演示数据 / 设置 / 凭据 / 缓存 / 学习通控制器
    models.py                 # 前后端契约（Assignment/ScanResult/QrCode/展示函数…）
    mock.py                   # 演示模式控制器（--demo）
    settings.py               # 设置读写/开机自启/单 exe 数据目录规则（默认 LOCALAPPDATA，便携覆盖）
    credentials.py            # 凭据 DPAPI 加密
    cache.py                  # 扫描结果缓存
    qrlogin.py                # 扫码登录协议（取二维码/轮询状态/刷新）
    service.py                # 真实控制器（只读扫描学习通 + 账号密码/扫码登录）
  ui\                         # 界面（macOS 风格）
    theme.py                  # 色板/缩放/字体封装
    glass.py                  # 壁纸毛玻璃引擎（壁纸读取/模糊/圆角卡片/透明色键）
    backdrop.py               # 玻璃/壁纸门面（Pillow 缺失时纯色兜底）
    glassui.py                # Canvas 玻璃控件（按钮/开关/分段控件/输入框）
    fonts.py                  # 内置 MiSans 进程私有注册 + 检测回退 + FixedText 等宽数字
    deskwin.py                # 桌面层锁定（最低图层/不激活）+ 工作区位置钳制
    tray.py                   # 系统托盘（折叠/恢复、托盘菜单、打开使用说明/关于与许可）
    widget.py                 # 主窗 CountdownApp（Hero/列表/滚动/迷你/拖动/折叠/扫描线程）
    settings_dialog.py        # 设置窗（账号/外观/刷新/其他，含窗口层级/毛玻璃开关）
    qr_dialog.py              # 扫码登录弹窗
  vendor\
    xuexitong_client.py       # 第三方学习通只读客户端（MIT，见下方声明）
    LICENSE-xuexitong-cli.txt # 第三方许可证
    NOTICE.md                 # 来源说明
  scripts\
    make_icon.py              # 生成 assets\app.ico（macOS 风格 squircle）
    make_shortcut.ps1         # 创建/删除桌面快捷方式（源码模式）
    install_misans.py         # 从官方下载并安装 MiSans（源码模式可选，--check/--uninstall/--force/--zip）
    build_single_exe.ps1      # 一键构建单文件 exe（内置 MiSans/图标/文档）→ dist\作业倒计时.exe
    accept_portable.py        # 单 exe 独立验收（内置字体/托盘/截图/版本/数据目录规则）
    capture_window.py         # 按窗口标题/PID 截图（真实模式自检）
    verify_desktop_layer.py   # 桌面层 z-order/非置顶/工作区钳制验证脚本（QA）
    smoke_test.ps1            # PowerShell 版 demo 冒烟（启动+截图+尺寸检查）
    build_portable.ps1        # （旧）多文件 zip 构建脚本，v1.0.x 使用；单 exe 版已不需要
    misans_launcher.py        # （旧）MiSans 安装器 exe 的打包入口；单 exe 版已不需要
  packaging\
    使用说明.txt               # 面向朋友的说明（会被内置进单 exe，托盘菜单可打开）
    第三方说明与许可.txt       # 第三方许可 / 隐私 / 免责声明（同上）
  tests\
    test_parsers.py           # vendor 纯解析函数离线单测
    test_core.py              # 设置/缓存/DPAPI/真实控制器单测
    test_qrlogin.py           # 扫码登录协议单测（假会话，不联网）
    test_fonts_glass.py       # 字体 fallback / FixedText / 玻璃纯函数单测（不联网）
    test_deskwin.py           # 桌面层锁定 / 工作区钳制纯函数单测（不联网）
    test_packaging.py         # 冻结（单 exe）数据目录规则 / 便携覆盖 / 自启命令单测
    test_e2e.py               # demo 端到端冒烟（主窗/迷你/设置/扫码/--no-glass 截图断言）
  docs\
    ARCHITECTURE.md           # 内部架构与契约文档
  build\                      # PyInstaller 中间产物（spec/版本信息/字体与文档暂存，构建机本地）
  dist\                       # 构建产物：单文件 作业倒计时.exe（v1.2.0）
  data\                       # 源码模式运行时数据（设置/cookie/缓存/加密凭据），勿手改、不上传
  shots\                      # 自检截图（ui_demo/ui_mini/ui_settings/ui_qr/qa_*…）
```

---

## 开发与自检（测试 / 图标 / 快捷方式）

所有命令在 `D:\chaoxing` 下执行，使用项目自带解释器。

### 跑测试

```bat
rem 解析器离线单测（不需联网、不需要账号）
D:\chaoxing\.venv\Scripts\python.exe -m unittest tests.test_parsers -v

rem 核心引擎单测（设置/缓存/DPAPI/真实控制器，不联网）
D:\chaoxing\.venv\Scripts\python.exe -m unittest tests.test_core -v

rem 扫码登录协议单测（假会话，不联网）
D:\chaoxing\.venv\Scripts\python.exe -m unittest tests.test_qrlogin -v

rem 字体 fallback / FixedText / 毛玻璃纯函数单测（不联网，不需要真实壁纸）
D:\chaoxing\.venv\Scripts\python.exe -m unittest tests.test_fonts_glass -v

rem 桌面层锁定与工作区钳制单测（不联网；窗口相关用例无 GUI 时自动 skip）
D:\chaoxing\.venv\Scripts\python.exe -m unittest tests.test_deskwin -v

rem 打包（单 exe）数据目录规则 / 便携覆盖 / 自启命令分支单测（子进程探测，不联网）
D:\chaoxing\.venv\Scripts\python.exe -m unittest tests.test_packaging -v

rem 端到端冒烟（需要 app.py；demo 模式不联网；
rem 生成 shots\qa_demo.png / qa_mini.png / qa_settings.png / qa_qr.png / qa_demo_solid.png）
D:\chaoxing\.venv\Scripts\python.exe -m unittest tests.test_e2e -v

rem 全部测试
D:\chaoxing\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

e2e 断言：每个用例退出码 0、截图存在且 >10KB；主窗/设置窗/扫码窗/迷你条各在合理尺寸范围内
（沿用 125% 缩放下的实际像素尺寸，不写死旧尺寸）；`--no-glass` 纯色兜底同样生成截图。

### 界面自检截图（UI 参数）

```bat
D:\chaoxing\.venv\Scripts\python.exe app.py --demo --screenshot shots\ui_demo.png
D:\chaoxing\.venv\Scripts\python.exe app.py --demo --mini --screenshot shots\ui_mini.png
D:\chaoxing\.venv\Scripts\python.exe app.py --demo --screenshot-settings shots\ui_settings.png
D:\chaoxing\.venv\Scripts\python.exe app.py --demo --screenshot-qr shots\ui_qr.png
D:\chaoxing\.venv\Scripts\python.exe app.py --demo --no-glass --screenshot shots\ui_demo_solid.png
```

### 毛玻璃引擎自检

```bat
rem 渲染一张示例玻璃卡片并截图到 shots\glass_preview.png
D:\chaoxing\.venv\Scripts\python.exe -m ui.glass
```

### 重新生成图标

```bat
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\make_icon.py
```
脚本用 Pillow 绘制 macOS 风格圆角 squircle（深蓝玻璃底 + 白色日历/时钟 + 蓝色高光），
写入含 16/32/48/64/128/256 六种尺寸的 `assets\app.ico`。

### 创建 / 删除桌面快捷方式

```bat
rem 创建（桌面「作业倒计时.lnk」，图标 assets\app.ico）
powershell -NoProfile -ExecutionPolicy Bypass -File D:\chaoxing\scripts\make_shortcut.ps1

rem 删除
powershell -NoProfile -ExecutionPolicy Bypass -File D:\chaoxing\scripts\make_shortcut.ps1 -Remove
```

快捷方式 = `wscript.exe` + `"D:\chaoxing\启动作业倒计时.vbs"`，工作目录 `D:\chaoxing`，
双击后由 `.venv\Scripts\pythonw.exe` 无窗口启动 `app.py`。

### MiSans 字体脚本（源码模式，可选）

源码模式想在本机安装 MiSans（单 exe 已内置字体，无需运行本脚本）：

```bat
D:\chaoxing\.venv\Scripts\python.exe scripts\install_misans.py            # 安装
D:\chaoxing\.venv\Scripts\python.exe scripts\install_misans.py --check    # 检查
D:\chaoxing\.venv\Scripts\python.exe scripts\install_misans.py --force    # 重装
D:\chaoxing\.venv\Scripts\python.exe scripts\install_misans.py --uninstall
D:\chaoxing\.venv\Scripts\python.exe scripts\install_misans.py --zip 路径\MiSans.zip
```

### 单 exe 隐藏自检（--font-check / --tray-check）

```bat
rem 检查内置 MiSans 注册情况 + Tk 实际识别（结果写「数据目录\font_check.txt」）
D:\chaoxing\dist\作业倒计时.exe --font-check

rem 托盘折叠/恢复自检（结果写「数据目录\tray_check.txt」，约 5 秒后自动退出）
D:\chaoxing\dist\作业倒计时.exe --tray-check
```

说明：两个自检都写**真实数据目录**（默认 `%LOCALAPPDATA%\ChaoxingCountdown\data`，
便携模式为 exe 同级 `data\`）；源码模式也可运行（`python app.py --font-check`）。
自检入口不受单实例限制。

### 桌面层验证（z-order / 工作区钳制）

脚本会自动启动 `app.py --demo`，再创建一个普通窗口压在它上面，
检查主窗是否在普通窗口之下、是否非置顶、是否完整落在屏幕工作区内，结束后自动清理进程：

```bat
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\verify_desktop_layer.py
```

正常输出示例：`[PASS] 主窗在普通窗口之下（桌面层生效）`、`[PASS] 主窗完整显示在工作区内`。

### 真实模式窗口截图（排查界面问题）

先启动程序（真实或 demo 模式均可），再运行：

```bat
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\capture_window.py --title 作业倒计时 --out shots\window.png
rem 或按进程 PID
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\capture_window.py --pid 12345
```

### 依赖

`requirements.txt`：`requests`、`pycryptodome`、`pillow`（毛玻璃渲染）、`pystray`（系统托盘）
均为**运行时依赖**；`.venv` 已装好，一般无需手动安装。

> **打包需要 `pyinstaller`**（仅开发机/构建机需要，运行时与最终用户都不需要安装）。
> `scripts\build_single_exe.ps1` 首次构建时会自动 `pip install pyinstaller`。

---

## 打包与分发（给朋友用）

正式交付物是一个**单文件 exe**：`dist\作业倒计时.exe`。朋友不需要 Python / .venv / 额外文件，
双击即可运行；**MiSans 字体、应用图标、使用说明与第三方许可都已内置在 exe 里**。

### 构建命令（开发机）

```bat
rem 构建单文件 exe（内置 4 个 MiSans 字重 + 图标 + 两篇说明文档）
powershell -NoProfile -ExecutionPolicy Bypass -File D:\chaoxing\scripts\build_single_exe.ps1

rem 只校验产物、不重新跑 PyInstaller（-SkipBuild）
powershell -NoProfile -ExecutionPolicy Bypass -File D:\chaoxing\scripts\build_single_exe.ps1 -SkipBuild
```

构建前需要：

- 项目 `.venv` 完整（`D:\chaoxing\.venv\Scripts\python.exe`）；
- 版本信息文件 `build\version_info_app.txt`（当前 v1.2.0）；
- MiSans 4 个 ttf：默认从本机 `%LOCALAPPDATA%\Microsoft\Windows\Fonts` 取，
  也可手动放到 `assets\fonts\`；
- 首次构建联网安装 PyInstaller（之后复用）。

构建脚本做的事：准备字体（Regular/Medium/Demibold/Semibold）→ 把 `packaging\*.txt`
复制到暂存 → PyInstaller onefile（`--add-data assets;assets`、`fonts_stage;assets\fonts`、
`docs_stage;assets\docs`）→ 产出 `dist\作业倒计时.exe`（约 42~45 MB）。

### 交付物内容（只有一个文件）

```
D:\chaoxing\dist\作业倒计时.exe     # 单文件程序 v1.2.0（约 42~45 MB；内置字体/图标/说明）
```

- 发给朋友**就发这一个 exe**（微信/网盘均可），不需要压缩包、不需要附带 data/ 或字体文件；
- exe 内不含任何登录态（data/ 是运行后才在数据目录生成的）；
- `dist\` 下不应出现任何 `.ttf/.otf`（字体已内置进 exe）。

### 数据目录规则（单 exe）

- **默认**：`%LOCALAPPDATA%\ChaoxingCountdown\data` ——
  exe 放桌面/下载/任意位置都不会在旁边生成 data 文件夹；
- **绿色便携**：exe 同级已存在 `data\` 目录或 `portable.txt` 文件 → 优先使用 exe 同级 `data\`，
  整个文件夹可拷到 U 盘/别的电脑并保留登录态；
- 开机自启：单 exe 版注册表 Run 值直接指向 exe 自身（源码模式才是 pythonw + app.py）。

### 内置字体的许可

- MiSans 版权归 **小米（Xiaomi）** 所有，可免费商用但须遵守官方 MiSans 许可协议；
  本程序**只在 exe 内内置字体用于界面显示，不单独分发字体文件**；
- 启动时用 `AddFontResourceExW(FR_PRIVATE)` 进程私有注册：不写系统字体目录/注册表，退出即释放；
- 完整第三方许可见内置文档：托盘右键 →「关于与许可」（源文件 `packaging\第三方说明与许可.txt`）。

### 托盘菜单里的文档入口

单 exe 内置两篇文档，朋友无需另找文件：

- 托盘右键 →「使用说明」→ 打开内置 `assets/docs/使用说明.txt`；
- 托盘右键 →「关于与许可」→ 打开内置 `assets/docs/第三方说明与许可.txt`。

### 独立验收（发出去之前）

一条命令自动验收（把 exe 单独复制到全新空目录 → 内置字体 `--font-check` → 托盘 `--tray-check` →
截图 → 版本/图标 → 默认/便携数据目录规则 → 自动清理；加 `--keep` 可保留临时目录）：

```bat
D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\accept_portable.py
rem 指定其它 exe / 保留临时目录
python scripts\accept_portable.py --exe dist\作业倒计时.exe --keep
```

> 说明：新 exe 首次执行可能被杀软实时扫描拖慢，脚本对自检入口的瞬时失败会自动重试一次。

验收要点（脚本自动断言）：

1. exe **单独**放在全新空目录也能运行（不依赖外部 dll/字体/文档）；
2. `--font-check` 报告 `fonts_bundled.files >= 4`、`registered >= 4`、Tk 实际识别到 MiSans；
   并检查 `docs_bundled`：使用说明与第三方许可都已内嵌；
3. `--tray-check` 三行结果齐全：托盘已创建、折叠后隐藏、从托盘恢复显示；
4. `--demo --screenshot` 主窗约 475×700、`--screenshot-settings` 约 525×725，均 >10KB；
5. FileVersion = **1.2.0**、图标存在、exe 大小合理；
6. 默认模式 exe 旁不生成 data（自检文件写在数据目录）；便携模式优先 exe 同级 `data\`。

### SmartScreen / 杀毒提示

exe 未购买代码签名证书，Windows 首次运行可能提示「Windows 已保护你的电脑」：
点「更多信息 → 仍要运行」。个别杀毒软件可能把 PyInstaller onefile 误报为风险，
把 exe 加入信任/白名单即可。建议提前告诉朋友（内置《使用说明》已写明这一点）。

> **提醒**：给朋友发 exe 即可；**不要**把你本机的 `data\`
> （或 `%LOCALAPPDATA%\ChaoxingCountdown`）一起发出去。exe 本身不含任何登录态。

---

## 卸载

**单文件 exe（普通用户）**

1. 托盘图标右键 →「退出作业倒计时」（或点窗口右上角 ✕ 退出）；
2. 如开过开机自启：先在 设置 →「其他」取消「开机自启」；
3. 直接删除 `作业倒计时.exe` 即可；
4. （可选）清除数据：删除 `%LOCALAPPDATA%\ChaoxingCountdown` 文件夹
   （绿色便携模式则删除 exe 同级 `data\`）；
5. （可选）源码模式安装过 MiSans 的，可运行 `scripts\install_misans.py --uninstall`。

> 单 exe 不写系统目录、不装服务/驱动/系统字体；删掉 exe（必要时清数据）即卸载干净。

**源码模式（开发机）**

1. 设置里取消「开机自启」；
2. 退出程序（✕ / 托盘退出），确认任务管理器没有 `pythonw.exe` 残留；
3. 删除桌面快捷方式：
   ```bat
   powershell -NoProfile -ExecutionPolicy Bypass -File D:\chaoxing\scripts\make_shortcut.ps1 -Remove
   ```
4. （可选）卸载安装过的 MiSans 字体：
   ```bat
   D:\chaoxing\.venv\Scripts\python.exe D:\chaoxing\scripts\install_misans.py --uninstall
   ```
5. 删除项目目录 `D:\chaoxing`；
6. （可选）删除字体下载缓存 `%TEMP%\chaoxing_misans_cache`。

> 本程序不写系统目录、不装服务；删除目录后无残留（若手动创建过开机自启项，请回到设置取消后再删）。

---

## 第三方代码声明

- **xuexitong-cli**：`vendor\xuexitong_client.py` 及 `vendor\LICENSE-xuexitong-cli.txt`
  来自开源项目 xuexitong-cli（学习通命令行/MCP 客户端），**MIT License**，
  来源：<https://github.com/DanMo661/xuexitong-cli>（`xuexitong_mcp/client.py`）。
  本项目未改动其网络请求目标与登录协议，仅调用其只读查询与解析函数。
- **MiSans 字体**：版权归 **小米（Xiaomi）** 所有，可免费商用但须遵守官方 MiSans 许可协议。
  单文件 exe **已内置** MiSans 字体（Regular/Medium/Demibold/Semibold），
  **仅用于本程序界面显示，不单独分发字体文件**（`dist\` 下无任何 ttf/otf）；
  启动时进程私有注册（`AddFontResourceExW` + `FR_PRIVATE`），不写系统字体目录/注册表。
  源码模式的 `scripts/install_misans.py` 只从官方（<https://hyperos.mi.com/font/>）下载安装，
  本仓库**不包含任何 MiSans 字体文件**。
- 内置说明文档：`packaging/使用说明.txt` 与 `packaging/第三方说明与许可.txt` 会随构建
  嵌入单 exe（托盘右键可打开）。
- **Pillow (PIL)**：毛玻璃渲染、截图与图标生成，HPND / PIL Software License。
- **pystray**：系统托盘（LGPL-3.0），其依赖 six（MIT）。
- 其他依赖：`requests`（Apache-2.0）、`pycryptodome`（BSD-2-Clause）；
  `PyInstaller`（GPL-2.0-or-later，含 bootloader 例外）仅用于构建 exe。

---

*本项目仅用于个人时间提醒，请遵守学习通平台使用条款；请勿用于任何违规用途。*

---

## macOS 移植交接

如果要把本项目完整移植到 MacBook（桌面层窗口、毛玻璃、菜单栏托盘、内置字体、打包签名等），
请直接阅读交接文档：**[docs/macOS移植交接文档.md](docs/macOS移植交接文档.md)**。
文档包含：功能清单、Windows 实现→macOS 方案对照、逐项实现代码骨架、模块改造清单、
P0-P4 实施计划、验收清单、风险与权限/签名说明，以及可直接带走的源码包说明。

---

## 三创赛 · 官网、下载量与匿名统计（v1.2.0 新增）

- **落地页/官网 + 数据看板**：`site/`（`index.html`、`stats.html`、`privacy.html`）；Cloudflare Pages Functions 在 `functions/api/`（下载计数、匿名安装/活跃、访问、公开聚合 `/api/stats`、Windows exe 流式代理 `/api/exe`）。
- **当前线上**：<https://chaoxing-countdown.pages.dev>（Cloudflare Pages + KV `chaoxing-stats`，绑定名 `my_kv`；数据从 0 开始）。
- **部署与操作**：见 **[growth/README.md](growth/README.md)**（Cloudflare Pages 部署/更新 → 统计口径 → 更新 exe/APK → 渠道二维码 → 验收/排障；EdgeOne 旧方案保留为备用）。
- **比赛材料与推广执行**：见 **[docs/三创赛数据统计与宣传方案.md](docs/三创赛数据统计与宣传方案.md)**（指标口径、四周计划、项目书/PPT 数据页模板、答辩 Q&A、合规红线）。
- **客户端匿名统计**：`core/telemetry.py` + `ui/consent_dialog.py`；首次启动弹一次说明，默认开启、可关闭（设置 → 其他 → 匿名使用统计）；只发随机安装 ID / 版本 / 平台 / install 与每日 active 事件，不含学习数据；服务端只存加盐哈希。
- **Android**：现有 APK 0.2.0 计入下载量；安装/活跃需按 `growth/android/INTEGRATION.md` 接入 `Telemetry.kt` 后重打 APK。
- **构建**：`scripts/build_single_exe.ps1` 会把 `assets/analytics.json`（部署后填 `landing_url`）打进 exe；`--telemetry-check` 可验证是否配置成功（不发送网络请求）。
