// POST /api/telemetry  或  GET /api/telemetry?event=active&id=...&platform=android&v=0.2.0&ch=...
// 匿名统计：只接收随机安装 ID、事件（install/active）、版本、平台、渠道；不接收账号/作业/内容。
// 服务端只保存：安装 ID 的加盐哈希（i_/a_ 事件键）；不保存原始安装 ID、不保存原始 IP。
import {
  CORS_HEADERS,
  dateKey,
  getKV,
  installHash,
  json,
  normalizePlatform,
  sanitizeChannel,
  validInstallId,
} from "./_lib.js";

export function onRequest({ request, env }) {
  return handle(request, env);
}

export function onRequestGet({ request, env }) {
  return handle(request, env);
}

export function onRequestPost({ request, env }) {
  return handle(request, env);
}

export function onRequestOptions() {
  return new Response(null, { status: 204, headers: { ...CORS_HEADERS, "Access-Control-Max-Age": "86400" } });
}

async function handle(request, env) {
  const method = String(request.method || "GET").toUpperCase();
  if (!["GET", "POST"].includes(method)) {
    return json({ ok: false, error: "method_not_allowed" }, 405);
  }
  let payload = {};
  try {
    if (method === "POST") {
      payload = await request.json();
      if (!payload || typeof payload !== "object") throw new Error("bad_json");
    } else {
      const url = new URL(request.url);
      payload = Object.fromEntries(url.searchParams.entries());
    }
  } catch (e) {
    return json({ ok: false, error: "invalid_payload" }, 400);
  }

  const event = String(payload.event || "").trim().toLowerCase();
  const id = String(payload.id || "").trim().toLowerCase();
  const platform = normalizePlatform(payload.platform || "");
  const version = String(payload.v || payload.version || "").trim().slice(0, 20);
  const channel = sanitizeChannel(payload.ch || payload.channel || "direct");

  if (!["install", "active"].includes(event)) return json({ ok: false, error: "unknown_event" }, 400);
  if (!validInstallId(id)) return json({ ok: false, error: "invalid_install_id" }, 400);
  if (!platform) return json({ ok: false, error: "invalid_platform" }, 400);
  if (version && !/^[0-9A-Za-z._+-]{1,20}$/.test(version)) {
    return json({ ok: false, error: "invalid_version" }, 400);
  }

  const kv = getKV(env);
  if (!kv) return json({ ok: false, error: "kv_not_bound" }, 503);

  try {
    const hash = await installHash(id, env);
    const day = dateKey();
    if (event === "install") {
      const key = `i_${platform}_${hash}`;
      const existing = await kv.get(key);
      let isNew = false;
      if (existing === null || existing === undefined || existing === "") {
        await kv.put(key, JSON.stringify({ v: version || "unknown", ch: channel, ts: Date.now() }));
        isNew = true;
      }
      return json({ ok: true, event, platform, is_new: isNew, day });
    }
    // active：每安装每天一个键（天然按天去重；不保存原始 ID）
    await kv.put(`a_${day}_${platform}_${hash}`, "1");
    return json({ ok: true, event, platform, day });
  } catch (e) {
    return json({ ok: false, error: "storage_error" }, 500);
  }
}
