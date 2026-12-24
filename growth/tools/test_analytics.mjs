// 本地单元测试（Node 22，无依赖）：node --test growth/tools/test_analytics.mjs
// 覆盖统计口径：下载去重、安装去重、活跃、访问、聚合、KV 绑定缺失、缓存、分页；
// 同时验证 Cloudflare KV 的 {name}/list_complete 返回形态、CF-Connecting-IP 与 WIN_DOWNLOAD_URL 覆盖。
import test from "node:test";
import assert from "node:assert/strict";
import { dateKey, lastNDates, isoDate, downloadTarget, clientIp } from "../../functions/api/_lib.js";
import * as dlMod from "../../functions/api/dl.js";
import * as telemetryMod from "../../functions/api/telemetry.js";
import * as pageviewMod from "../../functions/api/pageview.js";
import * as statsMod from "../../functions/api/stats.js";
import * as healthMod from "../../functions/api/health.js";

const BASE = "https://demo.edgeone.site";
const SALT = "unit_test_salt";

class MemKV {
  constructor() {
    this.m = new Map();
    this.listCalls = 0;
  }
  async get(key) {
    return this.m.has(key) ? this.m.get(key) : null;
  }
  async put(key, value) {
    if (!/^[A-Za-z0-9_]+$/.test(key)) throw new Error(`bad key: ${key}`);
    if (key.length > 512) throw new Error("key too long");
    this.m.set(key, String(value));
  }
  async list({ prefix = "", cursor = "", limit = 256 } = {}) {
    this.listCalls += 1;
    const keys = [...this.m.keys()].filter((k) => k.startsWith(prefix)).sort();
    const start = cursor ? keys.findIndex((k) => k >= cursor) : 0;
    const idx = start < 0 ? keys.length : start;
    const lim = Math.max(1, Math.min(256, Number(limit) || 256));
    const slice = keys.slice(idx, idx + lim);
    const next = idx + slice.length < keys.length ? keys[idx + slice.length] : null;
    return { complete: next === null, cursor: next, keys: slice.map((key) => ({ key })) };
  }
}

function makeCtx(kv, { url, method = "GET", headers = {}, body, ip = "10.0.0.1", salt = SALT } = {}) {
  const h = { "user-agent": "UnitTestUA/1.0", ...headers };
  if (body !== undefined) h["content-type"] = "application/json";
  const request = new Request(url, {
    method,
    headers: h,
    body: body === undefined ? undefined : typeof body === "string" ? body : JSON.stringify(body),
  });
  request.eo = { clientIp: ip };
  const env = kv ? { my_kv: kv, STATS_SALT: salt } : {};
  return { request, env, params: {} };
}

async function telemetry(kv, payload, opts = {}) {
  const ctx = makeCtx(kv, {
    url: `${BASE}/api/telemetry`,
    method: opts.method || "POST",
    body: opts.method === "GET" ? undefined : payload,
    ip: opts.ip || "10.0.0.1",
    headers: opts.headers || {},
  });
  if (opts.method === "GET") {
    const q = new URLSearchParams(payload).toString();
    ctx.request = new Request(`${BASE}/api/telemetry?${q}`, { headers: { "user-agent": "UnitTestUA/1.0" } });
    ctx.request.eo = { clientIp: opts.ip || "10.0.0.1" };
  }
  const res = await telemetryMod.onRequest(ctx);
  return { status: res.status, body: await res.json() };
}

async function download(kv, query, { ip = "10.0.0.1", ua = "UnitTestUA/1.0" } = {}) {
  const ctx = makeCtx(kv, {
    url: `${BASE}/api/dl?${new URLSearchParams(query).toString()}`,
    headers: { "user-agent": ua },
    ip,
  });
  const res = await dlMod.onRequest(ctx);
  return { status: res.status, location: res.headers.get("location") };
}

async function pageview(kv, channel, { ip = "10.0.0.1", ua = "UnitTestUA/1.0" } = {}) {
  const ctx = makeCtx(kv, {
    url: `${BASE}/api/pageview?ch=${encodeURIComponent(channel)}`,
    headers: { "user-agent": ua },
    ip,
  });
  const res = await pageviewMod.onRequest(ctx);
  return { status: res.status, body: await res.json() };
}

async function stats(kv, query = "") {
  const ctx = makeCtx(kv, { url: `${BASE}/api/stats${query}` });
  const res = await statsMod.onRequest(ctx);
  return { status: res.status, body: await res.json() };
}

const ID_A = "a1b2c3d4e5f60718293a4b5c6d7e8f90";
const ID_B = "b1b2c3d4e5f60718293a4b5c6d7e8f90";
const ID_C = "c1b2c3d4e5f60718293a4b5c6d7e8f90";

test("telemetry: install 去重 + active 按天去重 + 不落原始 ID", async () => {
  const kv = new MemKV();
  let r = await telemetry(kv, { event: "install", id: ID_A, platform: "windows", v: "1.2.0", ch: "wechat_group" });
  assert.equal(r.status, 200);
  assert.equal(r.body.ok, true);
  assert.equal(r.body.is_new, true);
  r = await telemetry(kv, { event: "install", id: ID_A.toUpperCase(), platform: "win", v: "1.2.0", ch: "wechat_group" });
  assert.equal(r.body.is_new, false, "同一安装 ID 重复上报不应新增");
  const installKeys = [...kv.m.keys()].filter((k) => k.startsWith("i_"));
  assert.equal(installKeys.length, 1);
  assert.equal(installKeys[0].startsWith("i_win_"), true);
  for (const k of kv.m.keys()) assert.equal(k.includes(ID_A), false, "KV key 不应包含原始安装 ID");

  r = await telemetry(kv, { event: "active", id: ID_A, platform: "windows", v: "1.2.0" });
  assert.equal(r.body.ok, true);
  await telemetry(kv, { event: "active", id: ID_A, platform: "windows", v: "1.2.0" });
  await telemetry(kv, { event: "active", id: ID_B, platform: "android", v: "0.2.0" });
  const activeKeys = [...kv.m.keys()].filter((k) => k.startsWith("a_"));
  assert.equal(activeKeys.length, 2, "同一天同一安装只产生一个 active 键");
});

test("telemetry: GET 方式（安卓简单接入）与校验失败", async () => {
  const kv = new MemKV();
  let r = await telemetry(kv, { event: "install", id: ID_B, platform: "android", v: "0.2.0", ch: "campus" }, { method: "GET" });
  assert.equal(r.status, 200);
  assert.equal(r.body.ok, true);
  r = await telemetry(kv, { event: "install", id: "short", platform: "android" });
  assert.equal(r.status, 400);
  r = await telemetry(kv, { event: "install", id: ID_C, platform: "linux" });
  assert.equal(r.status, 400);
  r = await telemetry(kv, { event: "boom", id: ID_C, platform: "win" });
  assert.equal(r.status, 400);
  r = await telemetry(kv, { event: "install", id: ID_C, platform: "win", v: "bad version!" });
  assert.equal(r.status, 400);
  r = await telemetry(null, { event: "install", id: ID_C, platform: "win" });
  assert.equal(r.status, 503);
});

test("download: 302 跳转 + 按日去重 + 渠道 + 原始请求计数", async () => {
  const kv = new MemKV();
  let r = await download(kv, { platform: "windows", ch: "wechat_group" });
  assert.equal(r.status, 302);
  assert.equal(r.location, "/downloads/chaoxing-countdown-win64.exe");
  await download(kv, { platform: "windows", ch: "wechat_group" }); // 同 IP+UA+日 → 去重
  await download(kv, { platform: "windows", ch: "wechat_group" }, { ip: "10.0.0.2" }); // 另一访客
  await download(kv, { platform: "android", ch: "campus" }, { ip: "10.0.0.3", ua: "AndroidUA/2.0" });
  const dKeys = [...kv.m.keys()].filter((k) => k.startsWith("d_"));
  const rKeys = [...kv.m.keys()].filter((k) => k.startsWith("r_"));
  assert.equal(dKeys.length, 3);
  assert.equal(rKeys.length, 4);
  assert.equal((await download(kv, { platform: "ios", ch: "x" })).status, 400);
  const noKv = await download(null, { platform: "windows" });
  assert.equal(noKv.status, 302, "KV 未绑定也必须保证能下载");
});

test("pageview: 按 IP+UA+渠道+日 去重", async () => {
  const kv = new MemKV();
  await pageview(kv, "wechat_group");
  await pageview(kv, "wechat_group");
  await pageview(kv, "campus_poster", { ip: "10.0.0.2" });
  const keys = [...kv.m.keys()].filter((k) => k.startsWith("v_"));
  assert.equal(keys.length, 2);
  await pageview(kv, "wechat_group", { ip: "10.0.0.9" });
  assert.equal([...kv.m.keys()].filter((k) => k.startsWith("v_")).length, 3);
});

test("stats: 聚合口径（下载/安装/活跃/访问/趋势）+ 缓存 + fresh", async () => {
  const kv = new MemKV();
  // 下载：3 个独立下载（2 win + 1 android），4 次请求
  await download(kv, { platform: "windows", ch: "wechat_group" });
  await download(kv, { platform: "windows", ch: "wechat_group" });
  await download(kv, { platform: "windows", ch: "wechat_group" }, { ip: "10.0.0.2" });
  await download(kv, { platform: "android", ch: "campus" }, { ip: "10.0.0.3", ua: "AndroidUA" });
  // 安装：win(A, wechat) + android(B, campus) + win(C, direct)
  await telemetry(kv, { event: "install", id: ID_A, platform: "windows", v: "1.2.0", ch: "wechat_group" });
  await telemetry(kv, { event: "install", id: ID_B, platform: "android", v: "0.2.0", ch: "campus" });
  await telemetry(kv, { event: "install", id: ID_C, platform: "windows", v: "1.2.0", ch: "direct" });
  // 活跃：今天 A/B/C；昨天 A + 一个历史 D
  await telemetry(kv, { event: "active", id: ID_A, platform: "windows" });
  await telemetry(kv, { event: "active", id: ID_B, platform: "android" });
  await telemetry(kv, { event: "active", id: ID_C, platform: "windows" });
  const days = lastNDates(30);
  const yesterday = days[days.length - 2];
  const oldHash = "d1b2c3d4e5f60718293a4b5c6d7e8f90";
  await kv.put(`a_${yesterday}_win_${oldHash}`, "1");
  // 访问：3 个独立访客
  await pageview(kv, "wechat_group");
  await pageview(kv, "campus", { ip: "10.0.0.2" });
  await pageview(kv, "campus", { ip: "10.0.0.3" });

  let r = await stats(kv, "?fresh=1");
  assert.equal(r.status, 200);
  const s = r.body;
  assert.equal(s.totals.downloads.unique, 3);
  assert.equal(s.totals.downloads.requests, 4);
  assert.equal(s.totals.downloads.windows, 2);
  assert.equal(s.totals.downloads.android, 1);
  assert.equal(s.totals.downloads.today, 3);
  assert.deepEqual(s.totals.downloads.by_channel, { wechat_group: 2, campus: 1 });
  assert.equal(s.totals.installs.total, 3);
  assert.equal(s.totals.installs.windows, 2);
  assert.equal(s.totals.installs.android, 1);
  assert.deepEqual(s.totals.installs.by_channel, { wechat_group: 1, campus: 1, direct: 1 });
  assert.deepEqual(s.totals.installs.by_version, { "1.2.0": 2, "0.2.0": 1 });
  assert.equal(s.totals.active.today, 3);
  assert.equal(s.totals.active.last7, 4, "今天 3 个 + 昨天 2 个（A 去重、D 另计）");
  assert.equal(s.totals.active.last30, 4);
  assert.equal(s.totals.active.by_platform.win.today, 2);
  assert.equal(s.totals.active.by_platform.android.today, 1);
  assert.equal(s.totals.pageviews.unique, 3);
  assert.equal(s.totals.pageviews.today, 3);
  assert.equal(s.trend.length, 14);
  assert.equal(s.trend[s.trend.length - 1].date, isoDate(dateKey()));
  assert.equal(s.trend[s.trend.length - 1].downloads, 3);
  assert.equal(s.trend[s.trend.length - 1].installs, 3);
  assert.equal(s.trend[s.trend.length - 1].active, 3);
  assert.equal(s.trend[s.trend.length - 1].pageviews, 3);
  assert.equal(s.meta.kv_keys_total >= 16, true);
  assert.ok(s.generated_at && s.generated_at_cn && s.definitions);

  // 缓存：新增下载后，不带 fresh 仍返回旧值；带 fresh 才是新值
  await download(kv, { platform: "windows", ch: "campus" }, { ip: "10.0.0.4" });
  const cached = await stats(kv);
  assert.equal(cached.body.totals.downloads.unique, 3, "25s 内应走缓存");
  const fresh = await stats(kv, "?fresh=1");
  assert.equal(fresh.body.totals.downloads.unique, 4);
  assert.equal(fresh.body.trend[fresh.body.trend.length - 1].downloads, 4);

  // KV 未绑定
  const noKv = await stats(null);
  assert.equal(noKv.status, 503);
  assert.equal(noKv.body.error, "kv_not_bound");
});

test("stats: 分页读取超过 256 个 key", async () => {
  const kv = new MemKV();
  for (let i = 0; i < 300; i += 1) {
    await kv.put(`a_${dateKey()}_win_${String(i).padStart(24, "0")}`, "1");
  }
  const r = await stats(kv, "?fresh=1");
  assert.equal(r.status, 200);
  assert.equal(r.body.totals.active.today, 300);
  assert.equal(r.body.totals.active.last7, 300);
  assert.ok(kv.listCalls >= 2, "应翻页读取");
});

test("health: KV 绑定检测", async () => {
  const kv = new MemKV();
  let ctx = makeCtx(kv, { url: `${BASE}/api/health` });
  let res = await healthMod.onRequest(ctx);
  let body = await res.json();
  assert.equal(body.ok, true);
  assert.equal(body.kv_bound, true);
  ctx = makeCtx(null, { url: `${BASE}/api/health` });
  res = await healthMod.onRequest(ctx);
  body = await res.json();
  assert.equal(body.kv_bound, false);
});

test("salt: 不同盐值 → 不同的安装哈希键", async () => {
  const kv1 = new MemKV();
  const kv2 = new MemKV();
  await telemetry(kv1, { event: "install", id: ID_A, platform: "windows", v: "1.2.0" });
  const ctx = makeCtx(kv2, {
    url: `${BASE}/api/telemetry`,
    method: "POST",
    body: { event: "install", id: ID_A, platform: "windows", v: "1.2.0" },
    salt: "another_salt",
  });
  await telemetryMod.onRequest(ctx);
  const k1 = [...kv1.m.keys()].find((k) => k.startsWith("i_"));
  const k2 = [...kv2.m.keys()].find((k) => k.startsWith("i_"));
  assert.ok(k1 && k2 && k1 !== k2);
});

test("Cloudflare KV 兼容：list 返回 {name} + list_complete + cursor 时统计完整", async () => {
  class CfKV extends MemKV {
    async list({ prefix = "", cursor = "", limit = 256 } = {}) {
      this.listCalls += 1;
      const keys = [...this.m.keys()].filter((k) => k.startsWith(prefix)).sort();
      const start = cursor ? keys.findIndex((k) => k >= cursor) : 0;
      const idx = start < 0 ? keys.length : start;
      const lim = Math.max(1, Math.min(3, Number(limit) || 3)); // 故意小页，强制翻页
      const slice = keys.slice(idx, idx + lim);
      const next = idx + slice.length < keys.length ? keys[idx + slice.length] : null;
      return {
        keys: slice.map((name) => ({ name })),
        list_complete: next === null,
        cursor: next || undefined,
      };
    }
  }
  const kv = new CfKV();
  for (let i = 0; i < 6; i += 1) {
    await kv.put(`d_20261225_win_direct_${String(i).padStart(16, "a")}`, "1");
  }
  await telemetry(kv, { event: "install", id: ID_C, platform: "windows", v: "1.2.0", ch: "cf" });
  const r = await stats(kv, "?fresh=1");
  assert.equal(r.status, 200);
  assert.equal(r.body.totals.downloads.unique, 6, "应翻页读全 Cloudflare KV 的 {name} keys");
  assert.equal(r.body.totals.installs.total, 1);
  assert.ok(kv.listCalls >= 2, "应发生翻页");
});

test("下载目标覆盖与 Cloudflare 客户端 IP", async () => {
  const kv = new MemKV();
  const ctx = makeCtx(kv, { url: `${BASE}/api/dl?platform=windows&ch=cf` });
  ctx.env.WIN_DOWNLOAD_URL = "/api/exe";
  const res = await dlMod.onRequest(ctx);
  assert.equal(res.status, 302);
  assert.equal(res.headers.get("location"), "/api/exe", "WIN_DOWNLOAD_URL 覆盖后跳代理");
  assert.equal(downloadTarget("win", { WIN_DOWNLOAD_URL: "https://example.com/a.exe" }), "https://example.com/a.exe");
  assert.equal(downloadTarget("win", {}), "/downloads/chaoxing-countdown-win64.exe");
  const req = new Request(BASE, { headers: { "cf-connecting-ip": "203.0.113.9", "x-forwarded-for": "10.0.0.1" } });
  assert.equal(clientIp(req), "203.0.113.9");
});
