# Android 端接入匿名统计 / 下载统计

## 现状

- 现有 APK：`site/downloads/chaoxing-countdown-android.apk`（`com.sunaolong.chaoxingcountdown`，versionName 0.2.0，versionCode 2，minSdk 26，已签名）。
- 落地页会把 APK 下载计入「Android 下载量」，**不需要改 APK**。
- 但「Android 安装量 / 独立用户 / 活跃」需要 APK 里加入一行上报调用；这需要 **Android 源码** 重新打包（当前只拿到 APK，无法改）。请把 Android 工程源码（或让做安卓的同学）按下面步骤接入，再把新 APK 发我替换。

## 接入步骤（Kotlin，约 10 分钟）

1. 把同目录的 `Telemetry.kt` 复制到 Android 工程：
   `app/src/main/java/com/sunaolong/chaoxingcountdown/telemetry/Telemetry.kt`
2. 把文件里的 `ENDPOINT` 替换为部署后的地址，例如：
   `https://xxxx.edgeone.site/api/telemetry`
   （域名由 EdgeOne Pages 部署后得到；与 Windows 客户端、落地页统计使用同一个 KV。）
3. 首次启动的隐私同意（建议放在现有引导/设置里，或复用下面的弹窗方案）：
   - 用户点「同意并开启」后：`Telemetry.setConsent(context, true)`；
   - 用户点「暂不开启」后：`Telemetry.setConsent(context, false)`。
   如果 App 还没有隐私弹窗，最小做法：在首启 `MainActivity` 里用 `AlertDialog` 展示与 Windows 版相同的说明（只发随机安装 ID/版本/平台/安装与活跃事件；不含学习通账号、密码、cookie、课程、作业；可随时关闭）。
4. 在 `Application.onCreate()`（或 `MainActivity.onCreate()` 的同意之后）调用：
   ```kotlin
   if (Telemetry.isEnabled(this)) {
       Telemetry.reportInstallIfNeeded(this)   // 首次安装：install + active
   }
   ```
   在 `MainActivity.onResume()`（每次回到前台）调用：
   ```kotlin
   if (Telemetry.isEnabled(this)) {
       Telemetry.reportActiveIfNeeded(this)    // 每天最多一次 active
   }
   ```
5. 在 App 的设置界面加「匿名使用统计」开关（与 Windows 的 `设置 → 其他 → 匿名使用统计` 对应）：
   ```kotlin
   switch.setOnCheckedChangeListener { _, checked ->
       Telemetry.setEnabled(context, checked)
       if (checked) Telemetry.reportActiveIfNeeded(context)
   }
   ```
6. 重新构建 release APK（保持包名 `com.sunaolong.chaoxingcountdown`、递增 versionCode/versionName），把 APK 与版本号/大小/SHA256 发回。
7. 我方更新 `site/downloads/chaoxing-countdown-android.apk`、`site/assets/config.js`（版本、大小、SHA256）与 `SHA256SUMS.txt`，推送后自动重新部署。

## 接口（与 Windows 共用）

`POST {landing}/api/telemetry`，JSON：

```json
{"event": "install", "id": "<32位十六进制随机ID>", "platform": "android", "v": "0.3.0", "ch": "direct"}
```

也支持 GET（调试用）：`/api/telemetry?event=active&id=...&platform=android&v=0.2.0&ch=direct`。

- 同一 `id` 的 `install` 只计一次；`active` 按天去重；服务端只存加盐哈希，不存原始 ID / IP。
- 校验：`id` 16~64 位十六进制；`platform` ∈ windows/win、android；`v` ≤20 字符；`ch` 仅字母数字下划线。
- 允许跨域（CORS `*`），可在 App 内或网页中调用。

## 注意

- 不要把任何学习通数据（账号、密码、cookie、课程、作业）塞进 payload；统计接口只接受上述字段。
- 如果安卓源码不在你们手上（只有 APK），本次校赛 Android 端只能统计到「下载量」；安装量/活跃只能用 Windows 端数据，项目书中请如实标注口径。
- 需要我直接改安卓源码的话，把 Android 工程文件夹发我（或放到 `D:\chaoxing` 下），我可以把 `Telemetry.kt` 接进去并出一版新 APK。
