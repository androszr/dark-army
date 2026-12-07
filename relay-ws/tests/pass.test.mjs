// relay-ws/tests/pass.test.mjs — the upgrade gate on a real ephemeral
// listener: no pass, no line, and a refused stranger touches nothing.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import WebSocket from "ws";
import relay from "../server.js";
import pass from "../pass.js";

const SECRET = "correct horse battery staple";
const CH = "0123456789abcdef0123456789abcdef";
const OTHER = "fedcba9876543210fedcba9876543210";
let server;
let base;

before(async () => {
  process.env.PUSH_SECRET = SECRET;
  server = relay.start(0);
  await new Promise((resolve) => server.once("listening", resolve));
  base = `ws://127.0.0.1:${server.address().port}`;
});

after(async () => {
  await server.stop();
});

function header(ch, side, { t = Math.floor(Date.now() / 1000), secret = SECRET } = {}) {
  const tag = pass.tagFor(pass.passFor(secret, ch), "ws", "GET", ch, side, t).toString("hex");
  return `${t}.${tag}`;
}

function attempt(ch, side, headers = {}) {
  return new Promise((resolve) => {
    const ws = new WebSocket(`${base}/ws?ch=${ch}&side=${side}`, { headers });
    ws.inbox = [];
    ws.on("message", (data) => ws.inbox.push(data.toString()));
    ws.on("unexpected-response", (_req, res) => resolve({ status: res.statusCode, ws }));
    ws.on("error", () => {});
    ws.on("open", () => resolve({ status: 101, ws }));
  });
}

const good = (ch, side) => ({ "x-dark-army-pass": header(ch, side) });
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test("no header is 401", async () => {
  const { status, ws } = await attempt(CH, "mac");
  assert.equal(status, 401);
  ws.terminate();
});

test("a tag for another channel, another side or a stale clock is 401", async () => {
  for (const headers of [
    { "X-Dark-Army-Pass": header(OTHER, "mac") },
    { "X-Dark-Army-Pass": header(CH, "phone") },
    { "X-Dark-Army-Pass": header(CH, "mac", { t: Math.floor(Date.now() / 1000) - 301 }) },
    { "X-Dark-Army-Pass": header(CH, "mac", { secret: "another password" }) },
  ]) {
    const { status, ws } = await attempt(CH, "mac", headers);
    assert.equal(status, 401);
    ws.terminate();
  }
});

test("PUSH_SECRET unset is 503, off and never open", async () => {
  delete process.env.PUSH_SECRET;
  try {
    const { status, ws } = await attempt(CH, "mac", good(CH, "mac"));
    assert.equal(status, 503);
    ws.terminate();
  } finally {
    process.env.PUSH_SECRET = SECRET;
  }
});

test("a good upgrade opens and pairs; the header name is read in any case", async () => {
  const mac = await attempt(CH, "mac", { "X-DARK-ARMY-PASS": header(CH, "mac") });
  assert.equal(mac.status, 101);
  const phone = await attempt(CH, "phone", good(CH, "phone"));
  assert.equal(phone.status, 101);
  await pause(100);
  assert.ok(mac.ws.inbox.includes("peer:1"));
  mac.ws.terminate();
  phone.ws.terminate();
  await pause(50);
});

test("a stranger's refused upgrade neither displaces a held side nor says peer:1", async () => {
  const mac = await attempt(CH, "mac", good(CH, "mac"));
  assert.equal(mac.status, 101);
  let closed = null;
  mac.ws.on("close", (code) => { closed = code; });
  await pause(50);
  const before = mac.ws.inbox.length;
  const stranger = await attempt(CH, "mac");
  const phoneStranger = await attempt(CH, "phone");
  assert.equal(stranger.status, 401);
  assert.equal(phoneStranger.status, 401);
  await pause(100);
  assert.equal(closed, null);
  assert.equal(mac.ws.inbox.length, before);
  assert.ok(!mac.ws.inbox.includes("peer:1"));
  mac.ws.terminate();
  await pause(50);
});

test("refused upgrades do not count against the per-address cap", async () => {
  const crowd = { "fly-client-ip": "203.0.113.50" };
  for (let i = 0; i < relay.MAX_CONNECTIONS_PER_ADDRESS + 1; i += 1) {
    const { status, ws } = await attempt(CH, "phone", crowd);
    assert.equal(status, 401);
    ws.terminate();
  }
  const ok = await attempt(CH, "phone", { ...crowd, ...good(CH, "phone") });
  assert.equal(ok.status, 101);
  ok.ws.terminate();
  await pause(50);
});
