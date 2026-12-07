// relay/lib/pass.js — the relay's pass check. Byte-for-byte the same file as
// relay-ws/pass.js (pinned by host/tests/test_relay_pass.py).
//
// pass = HMAC-SHA256(key = PUSH_SECRET, "dark-army relay pass v1|" + ch)
// tag  = HMAC-SHA256(key = pass, "dark-army relay tag v1|" + lane + "|" + verb
//                    + "|" + ch + "|" + target + "|" + t)
// header  X-Dark-Army-Pass: <t>.<tag hex>   (t = Unix seconds)
// The standing pass never crosses the wire; a tag is good for one channel,
// one method and one target for SKEW_SECONDS either side of t.
const crypto = require("node:crypto");

const PASS_HEADER_SHAPE = /^(\d{1,12})\.([0-9a-f]{64})$/;
const SKEW_SECONDS = 300;

function hmac(key, text) {
  return crypto.createHmac("sha256", key).update(text, "utf8").digest();
}

function passFor(secret, ch) {
  return hmac(Buffer.from(String(secret), "utf8"), `dark-army relay pass v1|${ch}`);
}

function tagFor(pass, lane, verb, ch, target, t) {
  return hmac(pass, `dark-army relay tag v1|${lane}|${verb}|${ch}|${target}|${t}`);
}

// "ok" | "unauthorized" | "clock". The shape fixes the tag at 32 bytes before
// timingSafeEqual (which throws on unequal lengths); the clock answer comes
// before the compare and leaks nothing, `t` being the caller's own.
function verify(secret, header, lane, verb, ch, target, nowSeconds) {
  const m = PASS_HEADER_SHAPE.exec(typeof header === "string" ? header : "");
  if (!secret || !m) return "unauthorized";
  const t = Number(m[1]);
  if (Math.abs(nowSeconds - t) > SKEW_SECONDS) return "clock";
  const expected = tagFor(passFor(secret, ch), lane, verb, ch, target, m[1]);
  const given = Buffer.from(m[2], "hex");
  return given.length === expected.length && crypto.timingSafeEqual(given, expected)
    ? "ok" : "unauthorized";
}

module.exports = { passFor, tagFor, verify, PASS_HEADER_SHAPE, SKEW_SECONDS };
