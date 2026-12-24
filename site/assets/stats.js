/* 数据看板：读取 /api/stats，渲染 KPI、平台分布、渠道表、趋势图；支持导出 CSV */
(function () {
  "use strict";
  var cfg = window.SITE_CONFIG || {};
  var channels = cfg.channels || {};
  var state = { data: null, lastAt: 0 };

  function $(id) { return document.getElementById(id); }
  function fmt(n) { return Number(n || 0).toLocaleString("zh-CN"); }
  function channelName(ch) { return channels[ch] || ch || "未知"; }
  function pct(part, total) { return total > 0 ? Math.round((Number(part) / Number(total)) * 1000) / 10 : 0; }
  function showError(msg) {
    var box = $("errBox");
    if (!box) return;
    box.textContent = msg;
    box.classList.add("show");
  }
  function hideError() {
    var box = $("errBox");
    if (box) box.classList.remove("show");
  }
  function setText(id, value) {
    var el = $(id);
    if (el) el.textContent = value;
  }

  function fetchStats(fresh) {
    hideError();
    var btn = $("btnRefresh");
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> 刷新中…'; }
    fetch("/api/stats" + (fresh ? "?fresh=1" : ""), { cache: "no-store" })
      .then(function (r) {
        return r.json().then(function (body) { return { ok: r.ok, status: r.status, body: body }; });
      })
      .then(function (res) {
        var d = res.body;
        if (!res.ok || !d || d.ok === false || !d.totals) {
          var hint = d && d.error === "kv_not_bound"
            ? "统计存储尚未绑定：请在 Cloudflare Pages 项目绑定 KV（变量名 my_kv）后刷新。"
            : "数据加载失败，请稍后重试。";
          throw new Error(hint);
        }
        state.data = d;
        state.lastAt = Date.now();
        render(d);
      })
      .catch(function (e) {
        showError((e && e.message) || "数据加载失败");
      })
      .finally(function () {
        if (btn) { btn.disabled = false; btn.innerHTML = "刷新数据"; }
      });
  }

  function render(d) {
    var t = d.totals || {};
    var dl = t.downloads || {};
    var ins = t.installs || {};
    var act = t.active || {};
    var pv = t.pageviews || {};
    setText("kpiDl", fmt(dl.unique));
    setText("kpiDlSub", "Windows " + fmt(dl.windows) + " · Android " + fmt(dl.android) + " · 今日 " + fmt(dl.today));
    setText("kpiDlReq", fmt(dl.requests));
    setText("kpiInstall", fmt(ins.total));
    setText("kpiInstallSub", "Windows " + fmt(ins.windows) + " · Android " + fmt(ins.android));
    setText("kpiActiveToday", fmt(act.today));
    setText("kpiActiveSub", "7 日活跃 " + fmt(act.last7) + " · 30 日活跃 " + fmt(act.last30));
    setText("kpiPv", fmt(pv.unique));
    setText("kpiPvSub", "今日访问 " + fmt(pv.today));
    setText("updatedAt", "数据更新于 " + (d.generated_at_cn || "—") + "（北京时间）");

    // 平台分布条
    renderBars("dlBars", [
      { label: "Windows", value: (dl.by_platform && dl.by_platform.win) || 0 },
      { label: "Android", value: (dl.by_platform && dl.by_platform.android) || 0 }
    ], dl.unique);
    renderBars("installBars", [
      { label: "Windows", value: ins.windows || 0 },
      { label: "Android", value: ins.android || 0 }
    ], ins.total);
    var actPlat = act.by_platform || {};
    renderBars("activeBars", [
      { label: "Windows", value: (actPlat.win && actPlat.win.today) || 0 },
      { label: "Android", value: (actPlat.android && actPlat.android.today) || 0 }
    ], act.today);

    // 渠道表
    var chMap = {};
    Object.keys(dl.by_channel || {}).forEach(function (ch) {
      chMap[ch] = chMap[ch] || { dl: 0, ins: 0, pv: 0 };
      chMap[ch].dl = dl.by_channel[ch];
    });
    Object.keys(ins.by_channel || {}).forEach(function (ch) {
      chMap[ch] = chMap[ch] || { dl: 0, ins: 0, pv: 0 };
      chMap[ch].ins = ins.by_channel[ch];
    });
    Object.keys(pv.by_channel || {}).forEach(function (ch) {
      chMap[ch] = chMap[ch] || { dl: 0, ins: 0, pv: 0 };
      chMap[ch].pv = pv.by_channel[ch];
    });
    var rows = Object.keys(chMap).map(function (ch) {
      return { ch: ch, dl: chMap[ch].dl, ins: chMap[ch].ins, pv: chMap[ch].pv };
    }).sort(function (a, b) { return (b.dl + b.pv) - (a.dl + a.pv); });
    fillTable("channelTable", rows.map(function (r) {
      return [channelName(r.ch), fmt(r.dl), fmt(r.ins), fmt(r.pv)];
    }), ["渠道", "下载量", "安装量", "访问人数"]);

    // 版本分布
    var vers = Object.keys(ins.by_version || {}).map(function (v) {
      return { v: v, n: ins.by_version[v] };
    }).sort(function (a, b) { return b.n - a.n; });
    fillTable("versionTable", vers.map(function (r) {
      return [r.v, fmt(r.n)];
    }), ["版本", "安装量"]);
    if (!vers.length) {
      fillTable("versionTable", [["暂无数据", "0"]], ["版本", "安装量"]);
    }

    drawTrend(d);
  }

  function renderBars(id, items, total) {
    var box = $(id);
    if (!box) return;
    box.textContent = "";
    items.forEach(function (it) {
      var row = document.createElement("div");
      row.className = "bar-row";
      var label = document.createElement("span");
      label.className = "bl";
      label.textContent = it.label;
      var track = document.createElement("span");
      track.className = "track";
      var fill = document.createElement("span");
      fill.className = "fill";
      var max = Math.max.apply(null, items.map(function (x) { return x.value; }).concat([1]));
      fill.style.width = Math.max(2, Math.round((it.value / max) * 100)) + "%";
      track.appendChild(fill);
      var val = document.createElement("span");
      val.className = "bv";
      val.textContent = fmt(it.value);
      row.appendChild(label);
      row.appendChild(track);
      row.appendChild(val);
      box.appendChild(row);
    });
  }

  function fillTable(id, rows, headers) {
    var table = $(id);
    if (!table) return;
    table.textContent = "";
    var thead = document.createElement("thead");
    var tr = document.createElement("tr");
    headers.forEach(function (h) {
      var th = document.createElement("th");
      th.textContent = h;
      tr.appendChild(th);
    });
    thead.appendChild(tr);
    table.appendChild(thead);
    var tbody = document.createElement("tbody");
    rows.forEach(function (cells) {
      var row = document.createElement("tr");
      cells.forEach(function (c, i) {
        var td = document.createElement("td");
        td.textContent = c;
        if (i > 0) td.className = "num";
        row.appendChild(td);
      });
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
  }

  function drawTrend(d) {
    var svg = $("trendChart");
    if (!svg) return;
    var NS = "http://www.w3.org/2000/svg";
    function el(name, attrs) {
      var n = document.createElementNS(NS, name);
      Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
      return n;
    }
    svg.textContent = "";
    var trend = d.trend || [];
    var W = 840, H = 280, L = 46, R = 18, T = 18, B = 46;
    var plotW = W - L - R, plotH = H - T - B;
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    var maxV = 1;
    trend.forEach(function (p) {
      maxV = Math.max(maxV, p.downloads || 0, p.installs || 0, p.active || 0);
    });
    maxV = Math.ceil(maxV * 1.15) || 1;
    var steps = 4;
    for (var i = 0; i <= steps; i += 1) {
      var val = Math.round((maxV / steps) * i);
      var y = T + plotH - (plotH * i) / steps;
      svg.appendChild(el("line", { x1: L, y1: y, x2: W - R, y2: y, stroke: "rgba(255,255,255,0.08)", "stroke-width": 1 }));
      var t = el("text", { x: L - 8, y: y + 4, "text-anchor": "end", fill: "#7c88ab", "font-size": 11 });
      t.textContent = String(val);
      svg.appendChild(t);
    }
    var n = Math.max(1, trend.length);
    var groupW = plotW / n;
    var barW = Math.max(3, Math.min(10, groupW / 4.2));
    var series = [
      { key: "downloads", color: "#6ea2ff", label: "下载量（去重）" },
      { key: "installs", color: "#4ade80", label: "安装量" },
      { key: "active", color: "#a78bfa", label: "活跃" }
    ];
    trend.forEach(function (p, idx) {
      var cx = L + groupW * idx + groupW / 2;
      var baseY = T + plotH;
      series.forEach(function (s, si) {
        var v = Number(p[s.key] || 0);
        var h = v > 0 ? Math.max(2, (v / maxV) * plotH) : 0;
        var x = cx - (series.length * barW + (series.length - 1) * 2) / 2 + si * (barW + 2);
        if (h > 0) {
          var rect = el("rect", { x: x, y: baseY - h, width: barW, height: h, rx: 2, fill: s.color, opacity: 0.9 });
          var title = el("title", {});
          title.textContent = p.date + " · " + s.label + " " + v;
          rect.appendChild(title);
          svg.appendChild(rect);
        }
      });
      if (idx % 2 === 0 || idx === n - 1) {
        var label = el("text", { x: cx, y: H - 16, "text-anchor": "middle", fill: "#8a96b8", "font-size": 10.5 });
        label.textContent = String(p.date || "").slice(5);
        svg.appendChild(label);
      }
    });
    svg.appendChild(el("line", { x1: L, y1: T + plotH, x2: W - R, y2: T + plotH, stroke: "rgba(255,255,255,0.16)", "stroke-width": 1 }));
    var legend = $("legend");
    if (legend) {
      legend.textContent = "";
      series.forEach(function (s) {
        var item = document.createElement("span");
        var dot = document.createElement("i");
        dot.style.background = s.color;
        item.appendChild(dot);
        item.appendChild(document.createTextNode(s.label));
        legend.appendChild(item);
      });
    }
  }

  function exportCsv() {
    var d = state.data;
    if (!d) return;
    var lines = [];
    lines.push("作业倒计时 · 数据导出");
    lines.push("导出时间(北京时间)," + (d.generated_at_cn || ""));
    lines.push("");
    lines.push("汇总指标,数值");
    lines.push("下载量(按日去重)," + d.totals.downloads.unique);
    lines.push("下载请求数(参考)," + d.totals.downloads.requests);
    lines.push("Windows 下载量," + d.totals.downloads.windows);
    lines.push("Android 下载量," + d.totals.downloads.android);
    lines.push("安装量(独立安装)," + d.totals.installs.total);
    lines.push("Windows 安装量," + d.totals.installs.windows);
    lines.push("Android 安装量," + d.totals.installs.android);
    lines.push("今日活跃," + d.totals.active.today);
    lines.push("7日活跃," + d.totals.active.last7);
    lines.push("30日活跃," + d.totals.active.last30);
    lines.push("落地页访问人数(按日去重)," + d.totals.pageviews.unique);
    lines.push("");
    lines.push("日期,下载量(去重),Windows下载,Android下载,下载请求数,安装量,活跃,访问人数");
    (d.trend || []).forEach(function (p) {
      lines.push([p.date, p.downloads, p.downloads_win, p.downloads_android, p.download_requests, p.installs, p.active, p.pageviews].join(","));
    });
    var blob = new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "chaoxing-countdown-stats-" + String(d.today || "") + ".csv";
    document.body.appendChild(a);
    a.click();
    setTimeout(function () {
      URL.revokeObjectURL(a.href);
      a.remove();
    }, 800);
  }

  function init() {
    var raw = $("rawJson");
    if (raw) raw.href = "/api/stats?fresh=1";
    var btnRefresh = $("btnRefresh");
    if (btnRefresh) btnRefresh.addEventListener("click", function () { fetchStats(true); });
    var btnCsv = $("btnCsv");
    if (btnCsv) btnCsv.addEventListener("click", exportCsv);
    fetchStats(false);
    setInterval(function () { fetchStats(false); }, 60000);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
