package com.sunaolong.chaoxingcountdown.telemetry

import android.content.Context
import android.content.SharedPreferences
import android.os.Build
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.UUID
import kotlin.concurrent.thread

/**
 * 作业倒计时 · Android 匿名使用统计（安装 / 每日活跃）
 *
 * 设计目标与 Windows 客户端 core/telemetry.py 完全一致：
 *  - 只发送：随机安装 ID、事件（install / active）、版本、平台（android）、渠道（默认 direct）。
 *  - 绝不发送：学习通账号密码、cookie、课程、作业、成绩、姓名、学号、手机号、设备标识/广告 ID。
 *  - 首次使用前请在 UI 中说明并取得同意（或沿用 App 已有隐私同意）；用户关闭统计后不得调用。
 *  - 失败静默、不重试风暴；安装事件每个安装只成功发送一次，活跃事件每天最多一次。
 *
 * 集成方式（详见同目录 INTEGRATION.md）：
 *  1. 把本文件复制到 Android 工程的 `com.sunaolong.chaoxingcountdown.telemetry` 包下；
 *  2. 把 ENDPOINT 替换为部署后的域名（如 https://xxx.edgeone.site/api/telemetry）；
 *  3. 在用户同意后调用：
 *        Telemetry.reportInstallIfNeeded(context)   // 首次启动（会顺带发一次 active）
 *        Telemetry.reportActiveIfNeeded(context)    // 每次 App 启动/回到前台
 *  4. 设置开关关闭时调用 `Telemetry.setEnabled(context, false)`，并在调用前判断 `Telemetry.isEnabled(context)`。
 */
object Telemetry {
    // 部署后替换为真实地址；与 Windows 客户端共用同一后端
    private const val ENDPOINT = "https://YOUR_DOMAIN.edgeone.site/api/telemetry"
    private const val PREFS = "cd_telemetry"
    private const val PLATFORM = "android"
    private const val DEFAULT_CHANNEL = "direct"

    private fun prefs(context: Context): SharedPreferences =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun isEnabled(context: Context): Boolean = prefs(context).getBoolean("enabled", true)

    /** 用户关闭/开启匿名统计（关闭后 report* 不会发送任何请求）。 */
    fun setEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit().putBoolean("enabled", enabled).apply()
    }

    /** 记录首次同意（可选）：同意后默认开启。 */
    fun setConsent(context: Context, granted: Boolean) {
        prefs(context).edit().putBoolean("enabled", granted).putBoolean("consent", true).apply()
    }

    /** 首次启动/安装后调用：发送 install（成功后记录），并发送当天 active。 */
    fun reportInstallIfNeeded(context: Context, channel: String = DEFAULT_CHANNEL) {
        report(context, channel = channel, needInstall = true)
    }

    /** 每次启动（或回到前台）调用：每天最多成功发送一次 active。 */
    fun reportActiveIfNeeded(context: Context, channel: String = DEFAULT_CHANNEL) {
        report(context, channel = channel, needInstall = false)
    }

    private fun report(context: Context, channel: String, needInstall: Boolean) {
        val app = context.applicationContext
        if (!isEnabled(app)) return
        val endpoint = ENDPOINT.trim().trimEnd('/')
        if (!endpoint.startsWith("http://") && !endpoint.startsWith("https://")) return
        if (endpoint.contains("YOUR_DOMAIN")) return

        val sp = prefs(app)
        val installId: String = sp.getString("install_id", null) ?: UUID.randomUUID().toString().replace("-", "").also {
            sp.edit().putString("install_id", it).apply()
        }
        val version = versionName(app)
        val today = todayKey()
        val safeChannel = channel.trim().lowercase().replace(Regex("[^a-z0-9]+"), "_").trim('_').ifEmpty { DEFAULT_CHANNEL }.take(24)

        thread(name = "cd-telemetry") {
            try {
                var installDone = sp.getBoolean("install_reported", false)
                if (needInstall && !installDone) {
                    if (!post(endpoint, "install", installId, version, safeChannel)) return@thread
                    sp.edit().putBoolean("install_reported", true).apply()
                    installDone = true
                }
                if (sp.getString("last_active_date", "") != today) {
                    if (!post(endpoint, "active", installId, version, safeChannel)) return@thread
                    sp.edit().putString("last_active_date", today).apply()
                }
            } catch (_: Exception) {
                // 统计失败不影响功能
            }
        }
    }

    private fun post(endpoint: String, event: String, installId: String, version: String, channel: String): Boolean {
        var conn: HttpURLConnection? = null
        return try {
            val payload = JSONObject().apply {
                put("event", event)
                put("id", installId)
                put("platform", PLATFORM)
                put("v", version)
                put("ch", channel)
            }.toString()
            conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 5000
                readTimeout = 5000
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
                setRequestProperty("Accept", "application/json")
                setRequestProperty("User-Agent", "ChaoxingCountdown/$version (android)")
            }
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(payload) }
            val code = conn.responseCode
            try { conn.inputStream?.close() } catch (_: Exception) {}
            code in 200..299
        } catch (_: Exception) {
            false
        } finally {
            try { conn?.disconnect() } catch (_: Exception) {}
        }
    }

    private fun versionName(context: Context): String {
        return try {
            val pm = context.packageManager
            val info = pm.getPackageInfo(context.packageName, 0)
            info.versionName ?: "unknown"
        } catch (_: Exception) {
            "unknown"
        }
    }

    private fun todayKey(): String {
        val fmt = SimpleDateFormat("yyyy-MM-dd", Locale.US)
        fmt.timeZone = TimeZone.getTimeZone("Asia/Shanghai")
        return fmt.format(Date())
    }
}
