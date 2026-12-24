/* 首页交互：渠道捕获、下载链接、访问统计、实时数据、配置渲染 */
(function () {
  "use strict";
  var cfg = window.SITE_CONFIG || {};
  var channels = cfg.channels || {};
  var channel = "direct";

  function normalizeChannel(raw) {
    var s = String(raw || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
    return s.slice(0, 24);
  }

  function getChannel() {
    var p = new URLSearchParams(location.search);
    var raw = p.get("ch") || p.get("utm_source") || "";
    var ch = normalizeChannel(raw);
    if (!ch) {
      try { ch = normalizeChannel(sessionStorage.getItem("cd_ch") || ""); } catch (e) { ch = ""; }
    }
    if (!ch) ch = normalizeChannel(cfg.defaultChannel || "direct") || "direct";
    try { sessionStorage.setItem("cd_ch", ch); } catch (e) { /* ignore */ }
    return ch;
  }

  function fmt(n) {
    var v = Number(n || 0);
    return v.toLocaleString("zh-CN");
  }

  function getPath(obj, path) {
    return String(path || "").split(".").reduce(function (o, k) { return o == null ? undefined : o[k]; }, obj);
  }

  function applyConfig() {
    document.querySelectorAll("[data-cfg]").forEach(function (el) {
      var v = getPath(cfg, el.getAttribute("data-cfg"));
      if (v !== undefined && v !== null && v !== "") el.textContent = v;
    });
    document.querySelectorAll("[data-link]").forEach(function (el) {
      var key = el.getAttribute("data-link");
      if (key === "repo" && cfg.repoUrl) el.href = cfg.repoUrl;
      if (key === "issues" && cfg.issuesUrl) el.href = cfg.issuesUrl;
    });
    var teamEl = document.querySelector("[data-team-line]");
    if (teamEl) {
      var bits = [];
      if (cfg.school) bits.push(cfg.school);
      if (cfg.team) bits.push(cfg.team);
      if (bits.length) teamEl.textContent = bits.join(" · ");
    }
    // Windows 文件大小/哈希未填时，显示「下载后见页面校验值」或 SHA 行隐藏
    document.querySelectorAll("[data-win-sha-row]").forEach(function (el) {
      if (!cfg.windows || !cfg.windows.sha256) el.style.display = "none";
    });
    document.querySelectorAll("[data-android-sha-row]").forEach(function (el) {
      if (!cfg.android || !cfg.android.sha256) el.style.display = "none";
    });
  }

  function wireDownloads() {
    channel = getChannel();
    document.querySelectorAll("[data-dl]").forEach(function (a) {
      var platform = a.getAttribute("data-dl");
      a.href = "/api/dl?platform=" + encodeURIComponent(platform) + "&ch=" + encodeURIComponent(channel);
    });
    var chEl = document.querySelector("[data-channel]");
    if (chEl) {
      chEl.textContent = channels[channel] || channel;
      var wrap = chEl.closest("[data-channel-wrap]");
      if (wrap) wrap.style.display = channel === "direct" ? "none" : "";
    }
  }

  function trackPageview() {
    try {
      if (sessionStorage.getItem("cd_pv")) return;
      sessionStorage.setItem("cd_pv", "1");
    } catch (e) { /* ignore */ }
    try {
      fetch("/api/pageview?ch=" + encodeURIComponent(channel), { method: "GET", keepalive: true }).catch(function () {});
    } catch (e) { /* ignore */ }
  }

  function setStat(key, value) {
    document.querySelectorAll('[data-stat="' + key + '"]').forEach(function (el) {
      el.textContent = value;
    });
  }

  function loadStats() {
    fetch("/api/stats", { cache: "no-store" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (d) {
        if (!d || d.ok === false || !d.totals) throw new Error((d && d.error) || "stats");
        var t = d.totals;
        setStat("downloads", fmt(t.downloads.unique));
        setStat("installs", fmt(t.installs.total));
        setStat("active_today", fmt(t.active.today));
        setStat("pageviews", fmt(t.pageviews.unique));
        setStat("downloads_win", fmt(t.downloads.windows));
        setStat("downloads_android", fmt(t.downloads.android));
        setStat("active_7d", fmt(t.active.last7));
        var upd = document.querySelector("[data-updated]");
        if (upd) upd.textContent = "数据更新于 " + (d.generated_at_cn || "—") + "（北京时间）";
        var note = document.querySelector("[data-stats-note]");
        if (note) {
          note.innerHTML =
            "实时数据已更新（" + (d.generated_at_cn || "—") + "，北京时间）；全部口径与原始 JSON 见 " +
            '<a href="stats.html">数据看板</a>，数据可公开核验。';
        }
      })
      .catch(function () {
        document.querySelectorAll("[data-stat]").forEach(function (el) {
          if (!el.textContent || el.textContent === "—" || el.textContent === "") el.textContent = "—";
        });
        var note = document.querySelector("[data-stats-note]");
        if (note) note.textContent = "实时数据暂时不可用（统计服务未就绪），稍后刷新重试。";
      });
  }

  function copySha() {
    document.querySelectorAll("[data-copy-sha]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var key = btn.getAttribute("data-copy-sha");
        var val = key === "windows" ? (cfg.windows && cfg.windows.sha256) : (cfg.android && cfg.android.sha256);
        if (!val) return;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(val).then(function () {
            var old = btn.textContent;
            btn.textContent = "已复制";
            setTimeout(function () { btn.textContent = old; }, 1500);
          }).catch(function () {});
        }
      });
    });
  }

  function init() {
    applyConfig();
    wireDownloads();
    trackPageview();
    loadStats();
    setInterval(loadStats, 60000);
    copySha();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
