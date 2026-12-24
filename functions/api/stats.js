// GET /api/stats[?fresh=1] —— 公开统计聚合（只读；JSON 可被评委/任何人直接核验）
import { CORS_HEADERS, collectStats, getKV, json } from "./_lib.js";

const CACHE_KEY = "z_stats_cache";
const CACHE_TTL_MS = 25000;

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
  if (!kv) {
    return json(
      {
        ok: false,
        error: "kv_not_bound",
        hint: "请在 EdgeOne Pages 项目里绑定 KV 命名空间，变量名设为 my_kv",
      },
      503
    );
  }
  let fresh = false;
  try {
    fresh = new URL(request.url).searchParams.get("fresh") === "1";
  } catch (e) {
    fresh = false;
  }
  if (!fresh) {
    try {
      const cached = await kv.get(CACHE_KEY);
      if (cached) {
        const obj = JSON.parse(cached);
        if (obj && obj.data && Date.now() - Number(obj.at || 0) < CACHE_TTL_MS) {
          return json(obj.data);
        }
      }
    } catch (e) {
      /* cache miss → 继续计算 */
    }
  }
  try {
    const data = await collectStats(kv, env, new Date());
    try {
      await kv.put(CACHE_KEY, JSON.stringify({ at: Date.now(), data }));
    } catch (e) {
      /* 缓存失败不影响返回 */
    }
    return json(data);
  } catch (e) {
    return json({ ok: false, error: "stats_failed" }, 500);
  }
}
