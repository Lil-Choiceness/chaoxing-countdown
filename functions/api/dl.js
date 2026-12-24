// GET /api/dl?platform=windows&ch=wechat_group
// 记录下载（写 KV 事件键）后 302 跳转到实际下载文件；即使 KV 未绑定也保证用户能下载。
import {
  CORS_HEADERS,
  dateKey,
  downloadTarget,
  getKV,
  json,
  normalizePlatform,
  randomHex,
  sanitizeChannel,
  visitorHash,
} from "./_lib.js";

export function onRequest({ request, env }) {
  return handle(request, env, false);
}

export function onRequestGet({ request, env }) {
  return handle(request, env, false);
}

export function onRequestOptions() {
  return new Response(null, { status: 204, headers: { ...CORS_HEADERS, "Access-Control-Max-Age": "86400" } });
}

async function handle(request, env, _isPost) {
  let platform = "";
  let channel = "direct";
  try {
    const url = new URL(request.url);
    platform = normalizePlatform(url.searchParams.get("platform") || url.searchParams.get("p") || "windows");
    channel = sanitizeChannel(url.searchParams.get("ch") || url.searchParams.get("channel") || "direct");
  } catch (e) {
    return json({ ok: false, error: "bad_request" }, 400);
  }
  const target = downloadTarget(platform, env);
  if (!target) return json({ ok: false, error: "unknown_platform" }, 400);

  const kv = getKV(env);
  if (kv) {
    try {
      const day = dateKey();
      const vh = await visitorHash(request, env, `dl:${platform}:${channel}`);
      await Promise.all([
        kv.put(`d_${day}_${platform}_${channel}_${vh}`, "1"),
        kv.put(`r_${day}_${platform}_${channel}_${randomHex(8)}`, "1"),
      ]);
    } catch (e) {
      // 统计失败不影响下载
    }
  }
  return new Response(null, {
    status: 302,
    headers: { Location: target, "Cache-Control": "no-store", ...CORS_HEADERS },
  });
}
