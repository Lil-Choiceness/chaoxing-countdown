/**
 * Windows 安装包下载代理（Cloudflare Pages Functions）。
 *
 * 背景：内嵌 MiSans 的单文件 exe 约 42.7MB，超过 Cloudflare Pages / EdgeOne 的 25MiB 单文件上限。
 * 方案：exe 仍保存在 GitHub 公开仓库（site/downloads/chaoxing-countdown-win64.exe，证据可查），
 * 由本函数从 GitHub raw 流式代理给用户，用户只访问我们的 pages.dev 域名。
 *
 * 注意：
 *  - 这里只负责“把文件流式转发”，下载量已经由 /api/dl 在 302 之前记入 KV；
 *  - 使用流式 Response，不把 43MB 读进内存；
 *  - 若 GitHub 仓库/文件名变化，可通过环境变量 WIN_EXE_URL 覆盖上游地址。
 */
const DEFAULT_URL =
  "https://raw.githubusercontent.com/Lil-Choiceness/chaoxing-countdown/main/site/downloads/chaoxing-countdown-win64.exe";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET,HEAD,OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

export async function onRequest(context) {
  const { request, env } = context || {};
  if (!request) return new Response("bad request", { status: 400 });
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS });
  }
  if (request.method !== "GET" && request.method !== "HEAD") {
    return new Response(JSON.stringify({ ok: false, error: "method_not_allowed" }), {
      status: 405,
      headers: { "Content-Type": "application/json; charset=utf-8", ...CORS },
    });
  }

  let target = DEFAULT_URL;
  try {
    if (env && env.WIN_EXE_URL) target = String(env.WIN_EXE_URL);
  } catch (e) {
    /* ignore */
  }

  let upstream;
  try {
    upstream = await fetch(target, {
      method: request.method === "HEAD" ? "HEAD" : "GET",
      headers: {
        "User-Agent": "chaoxing-countdown-download-proxy/1.0 (+https://github.com/Lil-Choiceness/chaoxing-countdown)",
        Accept: "application/octet-stream,*/*",
      },
      redirect: "follow",
    });
  } catch (e) {
    return new Response(JSON.stringify({ ok: false, error: "upstream_fetch_failed" }), {
      status: 502,
      headers: { "Content-Type": "application/json; charset=utf-8", ...CORS },
    });
  }

  if (!upstream.ok) {
    return new Response(
      JSON.stringify({ ok: false, error: "upstream_unavailable", status: upstream.status }),
      { status: 502, headers: { "Content-Type": "application/json; charset=utf-8", ...CORS } }
    );
  }

  const headers = new Headers(CORS);
  headers.set("Content-Type", "application/octet-stream");
  headers.set("Content-Disposition", 'attachment; filename="chaoxing-countdown-win64.exe"');
  headers.set("Cache-Control", "public, max-age=300");
  const len = upstream.headers.get("content-length");
  if (len) headers.set("Content-Length", len);
  const etag = upstream.headers.get("etag");
  if (etag) headers.set("ETag", etag);
  headers.set("X-Content-Source", "github-raw-proxy");

  if (request.method === "HEAD") {
    return new Response(null, { status: 200, headers });
  }
  return new Response(upstream.body, { status: 200, headers });
}
