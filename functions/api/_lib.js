// EdgeOne Pages Functions 共用逻辑：统计事件全部以「键」的形式写入 KV
// （键名只含字母/数字/下划线；不保存原始 IP、不保存原始安装 ID；无读改写计数器，天然避免并发丢数）。
// 路由：/functions/api/_lib.js 仅作为模块使用。

export const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

// 稳定下载文件名（放在 site/downloads/ 下；发新版时覆盖同名文件即可，链接不变）
export const DOWNLOADS = {
  win: "/downloads/chaoxing-countdown-win64.exe",
  android: "/downloads/chaoxing-countdown-android.apk",
};

/**
 * 实际下载跳转目标：优先使用项目环境变量（例如 Windows exe 超过 EdgeOne 单文件 25MB 限制时，
 * 把 exe 放到腾讯云 COS，并设置 WIN_DOWNLOAD_URL 为 COS 对象地址；APK 仍在 site/downloads/）。
 */
export function downloadTarget(platform, env) {
  try {
    if (env) {
      if (platform === "win" && env.WIN_DOWNLOAD_URL) return String(env.WIN_DOWNLOAD_URL);
      if (platform === "android" && env.ANDROID_DOWNLOAD_URL) return String(env.ANDROID_DOWNLOAD_URL);
    }
  } catch (e) {
    /* ignore */
  }
  return DOWNLOADS[platform] || "";
}

export const METRIC_DEFINITIONS = {
  downloads: "下载量（按日去重）：下载接口的独立请求数；同一 IP+UA+平台+渠道 同一天只计 1 次",
  download_requests: "下载请求数：下载接口被调用的总次数（含同设备重复点击），仅作参考",
  installs: "安装量（独立安装）：首次启动上报的匿名安装 ID 去重后的数量（卸载重装可能重复计数）",
  active: "活跃安装：某天有启动上报的去重安装 ID 数；7 日/30 日为区间内去重",
  pageviews: "访问人数（按日去重）：落地页访问的独立访客数（IP+UA 去重）",
};

export function json(data, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=UTF-8",
      "cache-control": "no-store",
      ...CORS_HEADERS,
      ...extraHeaders,
    },
  });
}

export function preflight() {
  return new Response(null, {
    status: 204,
    headers: { ...CORS_HEADERS, "Access-Control-Max-Age": "86400" },
  });
}

// /api/_lib 仅作为共享模块；如果被直接访问，返回 404，避免暴露内部细节。
export function onRequest() {
  return json({ ok: false, error: "not_found" }, 404);
}

export function getKV(env) {
  try {
    if (env && env.my_kv) return env.my_kv;
    if (env && env.KV) return env.KV;
  } catch (e) {
    /* ignore */
  }
  try {
    // EdgeOne Pages KV：控制台绑定变量名设为 my_kv 时，可直接以全局变量访问
    if (typeof my_kv !== "undefined" && my_kv) return my_kv;
  } catch (e) {
    /* ignore */
  }
  return null;
}

export function getSalt(env) {
  try {
    if (env && (env.STATS_SALT || env.stats_salt)) return String(env.STATS_SALT || env.stats_salt);
  } catch (e) {
    /* ignore */
  }
  return "chaoxing_countdown_stats_salt_v1";
}

export function randomHex(bytes = 8) {
  const arr = new Uint8Array(bytes);
  crypto.getRandomValues(arr);
  return Array.from(arr)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

/** 北京时间日期键 YYYYMMDD（与学习通/项目里的北京时间口径一致）。 */
export function dateKey(date = new Date()) {
  const cn = new Date(date.getTime() + 8 * 3600 * 1000);
  return cn.toISOString().slice(0, 10).replace(/-/g, "");
}

export function isoDate(key) {
  if (!/^\d{8}$/.test(String(key || ""))) return String(key || "");
  return `${key.slice(0, 4)}-${key.slice(4, 6)}-${key.slice(6, 8)}`;
}

export function lastNDates(n, todayKey = dateKey()) {
  const out = [];
  const y = Number(todayKey.slice(0, 4));
  const m = Number(todayKey.slice(4, 6));
  const d = Number(todayKey.slice(6, 8));
  const base = Date.UTC(y, m - 1, d);
  for (let i = n - 1; i >= 0; i -= 1) {
    const t = new Date(base - i * 86400000);
    out.push(
      `${t.getUTCFullYear()}${String(t.getUTCMonth() + 1).padStart(2, "0")}${String(
        t.getUTCDate()
      ).padStart(2, "0")}`
    );
  }
  return out;
}

/** 渠道白名单化：只允许小写字母/数字/下划线，≤24 字符，默认 direct。 */
export function sanitizeChannel(raw) {
  let s = String(raw == null ? "" : raw).trim().toLowerCase();
  s = s.replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return (s || "direct").slice(0, 24);
}

export function normalizePlatform(raw) {
  const s = String(raw == null ? "" : raw).trim().toLowerCase();
  if (["windows", "win", "win64", "win32"].includes(s)) return "win";
  if (["android", "apk"].includes(s)) return "android";
  if (["macos", "mac", "darwin"].includes(s)) return "mac";
  if (["ios", "iphone", "ipad"].includes(s)) return "ios";
  return "";
}

export function clientIp(request) {
  try {
    if (request && request.eo && request.eo.clientIp) return String(request.eo.clientIp);
  } catch (e) {
    /* ignore */
  }
  try {
    // 优先取 Cloudflare 的客户端 IP 头（Cloudflare Pages / Workers）；EdgeOne 由 request.eo.clientIp 提供。
    for (const name of ["cf-connecting-ip", "eo-client-ip", "x-forwarded-for", "x-real-ip"]) {
      const v = request && request.headers ? request.headers.get(name) : "";
      if (v) return String(v).split(",")[0].trim();
    }
  } catch (e) {
    /* ignore */
  }
  return "0.0.0.0";
}

export function userAgent(request) {
  try {
    return (request && request.headers && request.headers.get("user-agent")) || "";
  } catch (e) {
    return "";
  }
}

export async function sha256Hex(text) {
  const data = new TextEncoder().encode(String(text));
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export async function shortHash(text, n = 16) {
  return (await sha256Hex(text)).slice(0, n);
}

/** 访客/安装 ID 的不可逆哈希（加盐；不落原始 IP / 原始安装 ID）。 */
export async function visitorHash(request, env, extra = "") {
  return shortHash(
    `${getSalt(env)}|${clientIp(request)}|${userAgent(request)}|${extra}`,
    16
  );
}

export async function installHash(id, env) {
  return shortHash(`${getSalt(env)}|install|${String(id).toLowerCase()}`, 24);
}

export function validInstallId(id) {
  return /^[a-f0-9]{16,64}$/i.test(String(id || ""));
}

/** 读取全部 keys（自动翻页；KV 单页上限 256）。 */
export async function listKeys(kv, prefix = "", maxPages = 120) {
  const keys = [];
  const seen = new Set();
  let cursor = "";
  for (let page = 0; page < maxPages; page += 1) {
    let res;
    try {
      res = await kv.list({ prefix, cursor, limit: 256 });
    } catch (e) {
      break;
    }
    const pageKeys = Array.isArray(res && res.keys) ? res.keys : [];
    // EdgeOne KV: {key}；Cloudflare KV: {name}；两种都兼容
    const names = pageKeys
      .map((item) => (typeof item === "string" ? item : item && (item.name || item.key)))
      .filter(Boolean);
    let added = 0;
    for (const name of names) {
      if (!seen.has(name)) {
        seen.add(name);
        keys.push(name);
        added += 1;
      }
    }
    // EdgeOne: complete；Cloudflare: list_complete
    if (!names.length || (res && (res.complete || res.list_complete))) break;
    if (added === 0) break;
    const next = res && res.cursor ? String(res.cursor) : "";
    cursor = next || names[names.length - 1];
    if (!cursor) break;
  }
  return keys;
}

function parseTypedKey(key) {
  const parts = String(key).split("_");
  return parts;
}

/**
 * 聚合全部统计（只读 keys；i_ 安装键会读取 value 取版本/渠道/首次时间）。
 * 返回结构见 docs/三创赛数据统计与宣传方案.md。
 */
export async function collectStats(kv, env, now = new Date()) {
  const today = dateKey(now);
  const allKeys = await listKeys(kv, "");
  const dlKeys = [];
  const rawKeys = [];
  const installKeys = [];
  const activeKeys = [];
  const pvKeys = [];
  for (const key of allKeys) {
    const c = key[0];
    if (c === "d" && key[1] === "_") dlKeys.push(key);
    else if (c === "r" && key[1] === "_") rawKeys.push(key);
    else if (c === "i" && key[1] === "_") installKeys.push(key);
    else if (c === "a" && key[1] === "_") activeKeys.push(key);
    else if (c === "v" && key[1] === "_") pvKeys.push(key);
  }

  const dlByDay = {};
  const dlByPlatform = { win: 0, android: 0, mac: 0, ios: 0 };
  const dlByChannel = {};
  const dlTodayByPlatform = { win: 0, android: 0, mac: 0, ios: 0 };
  const ensureDay = (map, day) => {
    if (!map[day]) map[day] = { total: 0, win: 0, android: 0, mac: 0, ios: 0 };
    return map[day];
  };
  for (const key of dlKeys) {
    const p = parseTypedKey(key); // d_YYYYMMDD_platform_channel_hash
    if (p.length < 5) continue;
    const day = p[1];
    const platform = p[2];
    const channel = p.slice(3, -1).join("_") || "direct";
    if (!(platform in dlByPlatform)) continue;
    dlByPlatform[platform] += 1;
    dlByChannel[channel] = (dlByChannel[channel] || 0) + 1;
    ensureDay(dlByDay, day)[platform] += 1;
    dlByDay[day].total += 1;
    if (day === today) dlTodayByPlatform[platform] += 1;
  }

  const rawByDay = {};
  for (const key of rawKeys) {
    const p = parseTypedKey(key); // r_YYYYMMDD_platform_channel_rand
    if (p.length < 5) continue;
    const day = p[1];
    rawByDay[day] = (rawByDay[day] || 0) + 1;
  }

  // 访问
  const pvByDay = {};
  const pvByChannel = {};
  for (const key of pvKeys) {
    const p = parseTypedKey(key); // v_YYYYMMDD_channel_hash
    if (p.length < 4) continue;
    const day = p[1];
    const channel = p.slice(2, -1).join("_") || "direct";
    pvByDay[day] = (pvByDay[day] || 0) + 1;
    pvByChannel[channel] = (pvByChannel[channel] || 0) + 1;
  }

  // 安装
  const installByPlatform = { win: 0, android: 0, mac: 0, ios: 0 };
  const installByChannel = {};
  const installByVersion = {};
  const installByDay = {};
  const installDetails = await Promise.all(
    installKeys.map(async (key) => {
      const p = parseTypedKey(key); // i_platform_hash
      let value = null;
      try {
        value = await kv.get(key);
      } catch (e) {
        value = null;
      }
      let meta = null;
      if (value) {
        try {
          meta = JSON.parse(value);
        } catch (e) {
          meta = null;
        }
      }
      return { key, platform: p[1] || "", meta };
    })
  );
  for (const item of installDetails) {
    if (!(item.platform in installByPlatform)) continue;
    installByPlatform[item.platform] += 1;
    const meta = item.meta || {};
    const ch = sanitizeChannel(meta.ch || "direct");
    installByChannel[ch] = (installByChannel[ch] || 0) + 1;
    const ver = String(meta.v || "unknown").slice(0, 20);
    installByVersion[ver] = (installByVersion[ver] || 0) + 1;
    let day = "unknown";
    if (meta.ts) {
      const d = new Date(Number(meta.ts));
      if (!Number.isNaN(d.getTime())) day = dateKey(d);
    }
    installByDay[day] = (installByDay[day] || 0) + 1;
  }

  // 活跃
  const activeByDay = {};
  const activeRecords = [];
  for (const key of activeKeys) {
    const p = parseTypedKey(key); // a_YYYYMMDD_platform_hash
    if (p.length < 4) continue;
    const day = p[1];
    const platform = p[2];
    const hash = p[p.length - 1];
    if (!(platform in dlByPlatform)) continue;
    activeRecords.push({ day, platform, hash });
    if (!activeByDay[day]) activeByDay[day] = { total: 0, win: 0, android: 0, mac: 0, ios: 0 };
    activeByDay[day][platform] += 1;
    activeByDay[day].total += 1;
  }
  const dates = lastNDates(30, today);
  const dayIndex = new Map(dates.map((d, i) => [d, i]));
  const todayIndex = dates.length - 1;
  const rangeStart = (days) => Math.max(0, todayIndex - days + 1);
  function activeInRange(platform, days) {
    const start = rangeStart(days);
    const set = new Set();
    for (const r of activeRecords) {
      const idx = dayIndex.get(r.day);
      if (idx === undefined || idx < start) continue;
      if (platform && r.platform !== platform) continue;
      set.add(r.hash);
    }
    return set.size;
  }
  const activePlatforms = ["win", "android", "mac", "ios"];
  const activeByPlatform = {};
  for (const platform of activePlatforms) {
    activeByPlatform[platform] = {
      today: activeInRange(platform, 1),
      last7: activeInRange(platform, 7),
      last30: activeInRange(platform, 30),
    };
  }

  // 最近 14 天趋势
  const trendDates = lastNDates(14, today);
  const trend = trendDates.map((day) => ({
    date: isoDate(day),
    downloads: (dlByDay[day] && dlByDay[day].total) || 0,
    downloads_win: (dlByDay[day] && dlByDay[day].win) || 0,
    downloads_android: (dlByDay[day] && dlByDay[day].android) || 0,
    download_requests: rawByDay[day] || 0,
    installs: installByDay[day] || 0,
    active: (activeByDay[day] && activeByDay[day].total) || 0,
    pageviews: pvByDay[day] || 0,
  }));

  const downloadsUnique = dlKeys.length;
  const downloadsRequests = rawKeys.length;
  const installsTotal = installKeys.length;

  return {
    generated_at: now.toISOString(),
    generated_at_cn: new Date(now.getTime() + 8 * 3600 * 1000)
      .toISOString()
      .replace("T", " ")
      .slice(0, 19),
    timezone: "Asia/Shanghai",
    today,
    definitions: METRIC_DEFINITIONS,
    totals: {
      downloads: {
        unique: downloadsUnique,
        requests: downloadsRequests,
        today: dlTodayByPlatform.win + dlTodayByPlatform.android + dlTodayByPlatform.mac + dlTodayByPlatform.ios,
        windows: dlByPlatform.win,
        android: dlByPlatform.android,
        by_channel: dlByChannel,
        by_platform: { win: dlByPlatform.win, android: dlByPlatform.android, mac: dlByPlatform.mac, ios: dlByPlatform.ios },
      },
      installs: {
        total: installsTotal,
        windows: installByPlatform.win,
        android: installByPlatform.android,
        by_channel: installByChannel,
        by_version: installByVersion,
      },
      active: {
        today: activeInRange("", 1),
        last7: activeInRange("", 7),
        last30: activeInRange("", 30),
        by_platform: activeByPlatform,
      },
      pageviews: {
        unique: pvKeys.length,
        today: pvByDay[today] || 0,
        by_channel: pvByChannel,
      },
    },
    trend,
    meta: {
      kv_keys_total: allKeys.length,
      event_keys: dlKeys.length + rawKeys.length + installKeys.length + activeKeys.length + pvKeys.length,
    },
  };
}
