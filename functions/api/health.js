// GET /api/health —— 部署自检：KV 是否绑定、下载目标、服务时间
import { CORS_HEADERS, downloadTarget, getKV, json } from "./_lib.js";

export function onRequest({ env }) {
  return handle(env);
}

export function onRequestGet({ env }) {
  return handle(env);
}

export function onRequestOptions() {
  return new Response(null, { status: 204, headers: { ...CORS_HEADERS, "Access-Control-Max-Age": "86400" } });
}

function handle(env) {
  let kv = false;
  try {
    kv = Boolean(getKV(env));
  } catch (e) {
    kv = false;
  }
  let customSalt = false;
  try {
    customSalt = Boolean(env && (env.STATS_SALT || env.stats_salt));
  } catch (e) {
    customSalt = false;
  }
  return json({
    ok: true,
    service: "chaoxing-countdown-stats",
    version: 1,
    kv_bound: kv,
    custom_salt: customSalt,
    download_targets: {
      win: downloadTarget("win", env),
      android: downloadTarget("android", env),
    },
    server_time_utc: new Date().toISOString(),
  });
}
