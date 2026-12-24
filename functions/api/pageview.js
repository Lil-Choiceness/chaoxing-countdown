// GET /api/pageview?ch=wechat_group  —— 落地页访问（按 IP+UA+渠道+日 去重）
import {
  CORS_HEADERS,
  dateKey,
  getKV,
  json,
  sanitizeChannel,
  visitorHash,
} from "./_lib.js";

export function onRequest({ request, env }) {
  return handle(request, env);
}

export function onRequestGet({ request, env }) {
  return handle(request, env);
}

export function onRequestOptions() {
  return new Response(null, { status: 204, headers: { ...CORS_HEADERS, "Access-Control-Max-Age": "86400" } });
}

async function handle(request, env) {
  const kv = getKV(env);
  if (!kv) return json({ ok: false, error: "kv_not_bound" }, 503);
  try {
    const url = new URL(request.url);
    const channel = sanitizeChannel(url.searchParams.get("ch") || url.searchParams.get("channel") || "direct");
    const day = dateKey();
    const vh = await visitorHash(request, env, `pv:${channel}`);
    await kv.put(`v_${day}_${channel}_${vh}`, "1");
    return json({ ok: true, day, channel });
  } catch (e) {
    return json({ ok: false, error: "storage_error" }, 500);
  }
}
