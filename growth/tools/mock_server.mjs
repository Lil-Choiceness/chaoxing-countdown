// 本地预览/自测服务器（Node 18+，无第三方依赖）：
//   node growth/tools/mock_server.mjs [--port 8787]
// 模拟 Pages 静态站点 + /api/* Functions + KV（JSON 文件持久化到 growth/.local_kv.json）。
// 仅用于本地开发验证；生产以 Cloudflare Pages 为准（/api/exe 代理在线上由 CDN 提供）。
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..", "..");
const SITE = path.join(ROOT, "site");
const KV_FILE = path.join(ROOT, "growth", ".local_kv.json");
const FUNCTIONS = path.join(ROOT, "functions", "api");

const args = process.argv.slice(2);
const portArg = args.indexOf("--port");
const PORT = portArg >= 0 ? Number(args[portArg + 1]) : 8787;

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
  ".txt": "text/plain; charset=utf-8",
  ".exe": "application/octet-stream",
  ".apk": "application/vnd.android.package-archive",
};

class FileKV {
  constructor(file) {
    this.file = file;
    this.data = {};
    try {
      if (fs.existsSync(file)) this.data = JSON.parse(fs.readFileSync(file, "utf8")) || {};
    } catch (e) {
      this.data = {};
    }
  }
  save() {
    try {
      fs.writeFileSync(this.file, JSON.stringify(this.data, null, 0));
    } catch (e) {
      /* ignore */
    }
  }
  async get(key) {
    return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null;
  }
  async put(key, value) {
    if (typeof key !== "string" || !/^[A-Za-z0-9_]+$/.test(key)) throw new Error(`bad kv key: ${key}`);
    if (key.length > 512) throw new Error("kv key too long");
    const text = typeof value === "string" ? value : String(value);
    if (text.length > 25 * 1024 * 1024) throw new Error("kv value too large");
    this.data[key] = text;
    this.save();
  }
  async delete(key) {
    delete this.data[key];
    this.save();
  }
  async list({ prefix = "", cursor = "", limit = 256 } = {}) {
    const keys = Object.keys(this.data)
      .filter((k) => k.startsWith(prefix))
      .sort();
    const start = cursor ? keys.findIndex((k) => k >= cursor) : 0;
    const idx = start < 0 ? keys.length : start;
    const slice = keys.slice(idx, idx + Math.max(1, Math.min(256, Number(limit) || 256)));
    const next = idx + slice.length < keys.length ? keys[idx + slice.length] : null;
    return { complete: next === null, cursor: next, keys: slice.map((key) => ({ key })) };
  }
}

const KV = new FileKV(KV_FILE);
const ENV = { my_kv: KV, STATS_SALT: "local_test_salt" };

const ROUTES = {
  "/api/dl": "dl.js",
  "/api/telemetry": "telemetry.js",
  "/api/pageview": "pageview.js",
  "/api/stats": "stats.js",
  "/api/health": "health.js",
  "/api/_lib": "_lib.js",
};

async function runFunction(file, req, body) {
  const mod = await import(pathToFileURL(path.join(FUNCTIONS, file)).href + `?t=${Date.now()}`);
  const request = new Request(new URL(req.url, `http://127.0.0.1:${PORT}`), {
    method: req.method,
    headers: req.headers,
    body: ["GET", "HEAD"].includes(req.method) || body === undefined ? undefined : body,
  });
  request.eo = { clientIp: String(req.headers["x-forwarded-for"] || req.socket.remoteAddress || "127.0.0.1").split(",")[0].trim() };
  const handler = mod.onRequest || (req.method === "GET" ? mod.onRequestGet : mod.onRequestPost);
  if (typeof handler !== "function") {
    return new Response(JSON.stringify({ error: "no_handler" }), { status: 500, headers: { "content-type": "application/json" } });
  }
  return await handler({ request, env: ENV, params: {} });
}

function sendResponse(res, response) {
  const headers = {};
  response.headers.forEach((v, k) => {
    headers[k] = v;
  });
  res.writeHead(response.status, headers);
  response
    .arrayBuffer()
    .then((buf) => {
      res.end(Buffer.from(buf));
    })
    .catch(() => res.end());
}

const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, `http://127.0.0.1:${PORT}`);
    const pathname = url.pathname;
    if (pathname in ROUTES) {
      const chunks = [];
      for await (const chunk of req) chunks.push(chunk);
      const body = chunks.length ? Buffer.concat(chunks) : undefined;
      const response = await runFunction(ROUTES[pathname], { url: req.url, method: req.method, headers: req.headers, socket: req.socket }, body);
      return sendResponse(res, response);
    }
    // 静态文件
    let rel = decodeURIComponent(pathname);
    if (rel === "/") rel = "/index.html";
    if (rel === "/stats") rel = "/stats.html";
    if (rel === "/privacy") rel = "/privacy.html";
    const filePath = path.normalize(path.join(SITE, rel));
    if (!filePath.startsWith(SITE) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
      res.writeHead(404, { "content-type": "text/plain; charset=utf-8" });
      return res.end("404 Not Found: " + rel);
    }
    const ext = path.extname(filePath).toLowerCase();
    const stat = fs.statSync(filePath);
    res.writeHead(200, {
      "content-type": MIME[ext] || "application/octet-stream",
      "content-length": stat.size,
      "cache-control": ext === ".html" ? "no-cache" : "public, max-age=300",
    });
    fs.createReadStream(filePath).pipe(res);
  } catch (e) {
    res.writeHead(500, { "content-type": "text/plain; charset=utf-8" });
    res.end("500 " + (e && e.message ? e.message : e));
  }
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`[mock] http://127.0.0.1:${PORT}  (site=${SITE})`);
  console.log(`[mock] KV file: ${KV_FILE}`);
});
