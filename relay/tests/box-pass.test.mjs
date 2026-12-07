// relay/tests/box-pass.test.mjs — the pass gate in box.js against an
// in-memory stand-in for Upstash, counting every fetch: a refused request
// must spend zero storage commands.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import crypto from 'node:crypto';
import { Readable } from 'node:stream';
import { createRequire } from 'node:module';

const pass = createRequire(import.meta.url)('../lib/pass.js');
const source = fs.readFileSync(new URL('../api/box.js', import.meta.url), 'utf8');
const vector = JSON.parse(fs.readFileSync(
  new URL('../../host/tests/fixtures/relay-pass/vector.json', import.meta.url), 'utf8'));
const SECRET = 'correct horse battery staple';
const CH = '00000000000000000000000000000001';
const OTHER = '00000000000000000000000000000002';

function harness({ secret = SECRET } = {}) {
  const store = new Map();
  const counter = { fetches: 0, commands: [] };
  const fetch = async (_url, init) => {
    counter.fetches += 1;
    const rows = JSON.parse(init.body).map(([cmd, key, ...rest]) => {
      counter.commands.push(cmd);
      if (cmd === 'INCR') { store.set(key, (store.get(key) || 0) + 1); return { result: store.get(key) }; }
      if (cmd === 'LPUSH') { store.set(key, [rest[0], ...(store.get(key) || [])]); return { result: 1 }; }
      if (cmd === 'RPOP') { const list = store.get(key) || []; return { result: list.length ? list.pop() : null }; }
      return { result: 1 };
    });
    return { ok: true, json: async () => rows };
  };
  const env = { KV_REST_API_URL: 'https://redis', KV_REST_API_TOKEN: 't' };
  if (secret) env.PUSH_SECRET = secret;
  const context = {
    module: { exports: null },
    require: name => (name === 'node:crypto' ? crypto : name === '../lib/pass.js' ? pass : {}),
    process: { env }, Buffer, URL, setTimeout, clearTimeout, fetch, Math, Date,
  };
  vm.runInNewContext(source, context);
  async function call({ method = 'POST', ch = CH, dir = 'to-mac', header, query = '' }) {
    const req = Readable.from(method === 'POST' ? [Buffer.from('envelope')] : []);
    req.method = method;
    req.url = `/api/box?ch=${ch}&dir=${dir}${query}`;
    req.headers = { 'x-real-ip': '192.0.2.1' };
    if (header !== undefined) req.headers['X-Dark-Army-Pass'.toLowerCase()] = header;
    const res = { statusCode: 0, setHeader() {}, end(text) { this.text = text; } };
    await context.module.exports(req, res);
    return res;
  }
  return { counter, store, call };
}

const header = ({ ch = CH, verb = 'POST', dir = 'to-mac', lane = 'box', t, secret = SECRET } = {}) => {
  const when = t ?? Math.floor(Date.now() / 1000);
  const tag = pass.tagFor(pass.passFor(secret, ch), lane, verb, ch, dir, when).toString('hex');
  return `${when}.${tag}`;
};

test('no header: 401 unauthorized and not one storage command', async () => {
  const h = harness();
  const res = await h.call({});
  assert.equal(res.statusCode, 401);
  assert.equal(res.text, 'unauthorized');
  assert.equal(h.counter.fetches, 0);
});

test('malformed headers: 401 and no storage command', async () => {
  const h = harness();
  const good = header();
  const [t, tag] = good.split('.');
  for (const bad of [`${t}.${tag.slice(0, 60)}`, `${t}.${'z'.repeat(64)}`, `${t}${tag}`,
    `1234567890123.${tag}`, `${t}.${tag.toUpperCase()}`, '', '.', `${t}.${tag}.x`]) {
    const res = await h.call({ header: bad });
    assert.equal(res.statusCode, 401, bad);
  }
  assert.equal(h.counter.fetches, 0);
});

test('wrong tag: 401 and no storage command', async () => {
  const h = harness();
  const res = await h.call({ header: header({ secret: 'another password' }) });
  assert.equal(res.statusCode, 401);
  assert.equal(h.counter.fetches, 0);
});

test('a tag for another channel is refused', async () => {
  const h = harness();
  const res = await h.call({ header: header({ ch: OTHER }) });
  assert.equal(res.statusCode, 401);
  assert.equal(h.counter.fetches, 0);
});

test('a tag for the other direction is refused', async () => {
  const h = harness();
  const res = await h.call({ header: header({ dir: 'to-phone' }) });
  assert.equal(res.statusCode, 401);
  assert.equal(h.counter.fetches, 0);
});

test('a GET tag used on a POST is refused', async () => {
  const h = harness();
  const res = await h.call({ method: 'POST', header: header({ verb: 'GET' }) });
  assert.equal(res.statusCode, 401);
  assert.equal(h.counter.fetches, 0);
});

test('the socket lane tag does not open the mailbox', async () => {
  const h = harness();
  const res = await h.call({ header: header({ lane: 'ws' }) });
  assert.equal(res.statusCode, 401);
  assert.equal(h.counter.fetches, 0);
});

test('stale time (301 s old): 401 clock and no storage command', async () => {
  const h = harness();
  const res = await h.call({ header: header({ t: Math.floor(Date.now() / 1000) - 301 }) });
  assert.equal(res.statusCode, 401);
  assert.equal(res.text, 'clock');
  assert.equal(h.counter.fetches, 0);
});

test('future time (301 s ahead): 401 clock and no storage command', async () => {
  const h = harness();
  const res = await h.call({ header: header({ t: Math.floor(Date.now() / 1000) + 301 }) });
  assert.equal(res.statusCode, 401);
  assert.equal(res.text, 'clock');
  assert.equal(h.counter.fetches, 0);
});

test('no PUSH_SECRET: 503 unconfigured and no storage command', async () => {
  const h = harness({ secret: '' });
  const res = await h.call({ header: header() });
  assert.equal(res.statusCode, 503);
  assert.equal(res.text, 'unconfigured');
  assert.equal(h.counter.fetches, 0);
});

test('an unsupported method is 405 and spends nothing', async () => {
  const h = harness();
  const res = await h.call({ method: 'PUT', header: header() });
  assert.equal(res.statusCode, 405);
  assert.equal(h.counter.fetches, 0);
});

test('a bad shape is 400 before the gate', async () => {
  const h = harness();
  assert.equal((await h.call({ ch: 'short' })).statusCode, 400);
  assert.equal(h.counter.fetches, 0);
});

test('a good POST reaches the mailbox', async () => {
  const h = harness();
  const res = await h.call({ header: header() });
  assert.equal(res.statusCode, 200);
  assert.ok(h.counter.commands.includes('LPUSH'));
});

test('a good GET reaches the mailbox: 204 empty, 200 with an envelope', async () => {
  const h = harness();
  const get = () => h.call({ method: 'GET', dir: 'to-mac', header: header({ verb: 'GET' }) });
  assert.equal((await get()).statusCode, 204);
  assert.equal((await h.call({ header: header() })).statusCode, 200);
  const res = await get();
  assert.equal(res.statusCode, 200);
  assert.equal(res.text, 'envelope');
});

test('a header name in any case is read', async () => {
  const h = harness();
  const res = await h.call({ header: header() });
  assert.equal(res.statusCode, 200);
});

test('the rate cap still bounds a pass holder', async () => {
  const h = harness();
  const rate = Number(source.match(/const RATE_PER_MINUTE = (\d+)/)[1]);
  for (let i = 0; i < rate; i += 1) assert.equal((await h.call({ header: header() })).statusCode, 200);
  assert.equal((await h.call({ header: header() })).statusCode, 429);
});

test('the shared vector verifies', () => {
  for (const row of vector.cases) {
    assert.equal(pass.passFor(vector.secret, row.ch).toString('hex'), row.pass);
    const [t, tag] = row.header.split('.');
    assert.equal(pass.tagFor(Buffer.from(row.pass, 'hex'), row.lane, row.verb, row.ch, row.target, t)
      .toString('hex'), tag);
    assert.equal(pass.verify(vector.secret, row.header, row.lane, row.verb, row.ch, row.target,
      Number(t)), 'ok');
  }
});
