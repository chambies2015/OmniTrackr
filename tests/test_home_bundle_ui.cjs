// Home start-up requests sent as one bundle (home-prefetch.js + /api/home/bundle, Dec 5 2026):
// one request goes up, each streamed answer is handed to its card once, and anything the bundle
// didn't bring (an error line, a missing line, a failed bundle) is fetched by the card as before.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SOURCE = fs.readFileSync(path.join(__dirname, '../app/static/home-prefetch.js'), 'utf8');
const ORIGIN = 'https://omnitrackr.xyz';
const PICKS = '/api/for-you/picks';
const STREAMING = '/api/streaming';

function streamOf(text, pieces) {
  const bytes = new TextEncoder().encode(text);
  const size = Math.max(1, Math.ceil(bytes.length / pieces));
  return new ReadableStream({
    start(controller) {
      for (let at = 0; at < bytes.length; at += size) controller.enqueue(bytes.slice(at, at + size));
      controller.close();
    },
  });
}

// bundle(addresses) returns { status, lines } or throws; lines default to a 200 answer for each address.
function setup({ bundle, pieces = 7 } = {}) {
  const sent = [];
  const storage = { omnitrackr_token: 'tok' };
  const fetch = (input, init) => {
    const url = String(input);
    sent.push({ url, init });
    if (url.startsWith('/api/home/bundle?')) {
      const asked = new URLSearchParams(url.split('?')[1]).getAll('a');
      let plan;
      try {
        plan = bundle ? bundle(asked) : { status: 200 };
      } catch (error) {
        return Promise.reject(error);
      }
      const lines = plan.lines || asked.map(a => ({ a, s: 200, t: 'application/json', b: JSON.stringify({ from: 'bundle', a }) }));
      const body = lines.map(line => (typeof line === 'string' ? line : JSON.stringify(line))).join('\n') + '\n';
      return Promise.resolve(new Response(plan.status === 200 ? streamOf(body, pieces) : 'nope', { status: plan.status }));
    }
    return Promise.resolve(new Response(JSON.stringify({ from: 'network', url }), { status: 200 }));
  };
  const window = {
    location: { pathname: '/', href: `${ORIGIN}/`, origin: ORIGIN },
    localStorage: {
      getItem: key => (key in storage ? storage[key] : null),
      setItem: (key, value) => { storage[key] = String(value); },
    },
    fetch,
    setTimeout: () => 0,
    addEventListener: () => {},
  };
  const context = {
    window, URL, URLSearchParams, Promise, Map, Set, JSON, Error, String, Boolean, Array, Math, Number, Date,
    Response, TextDecoder, encodeURIComponent, DOMException,
  };
  vm.runInNewContext(SOURCE, context);
  return { window, sent };
}

test('every address goes up in one bundle request with the stored token', () => {
  const page = setup();
  assert.equal(page.sent.length, 1);
  const { url, init } = page.sent[0];
  assert.ok(url.startsWith('/api/home/bundle?a='));
  const asked = new URLSearchParams(url.split('?')[1]).getAll('a');
  assert.deepEqual(asked, Array.from(page.window.OmniHomePrefetch.addresses(), ([, address]) => address));
  assert.equal(init.headers.Authorization, 'Bearer tok');
  assert.equal(init.credentials, 'same-origin');
  assert.ok(url.length < 6000, `bundle address is ${url.length} characters`);
});

test('cards are handed their streamed answer once, then go to the network', async () => {
  const page = setup();
  const first = await page.window.fetch(PICKS, { headers: { Accept: 'application/json' } });
  assert.equal(first.ok, true);
  assert.deepEqual(await first.json(), { from: 'bundle', a: PICKS });
  assert.equal(first.headers.get('content-type'), 'application/json');
  assert.equal(page.sent.length, 1);
  const again = await page.window.fetch(PICKS);
  assert.deepEqual(await again.json(), { from: 'network', url: PICKS });
  assert.equal(page.sent.length, 2);
});

test('an answer split across stream chunks still arrives whole', async () => {
  const page = setup({ pieces: 400 });
  const answer = await page.window.fetch(STREAMING);
  assert.deepEqual(await answer.json(), { from: 'bundle', a: STREAMING });
  assert.equal(page.sent.length, 1);
});

test('an error line, a broken line or a missing line sends that card to the network', async () => {
  const page = setup({
    bundle: asked => ({
      status: 200,
      lines: [
        { a: PICKS, s: 500, t: 'application/json', b: '{"detail":"x"}' },
        '{not json',
        ...asked.filter(a => a !== PICKS && a !== STREAMING)
          .map(a => ({ a, s: 200, t: 'application/json', b: '{}' })),
      ],
    }),
  });
  const picks = await page.window.fetch(PICKS);
  assert.deepEqual(await picks.json(), { from: 'network', url: PICKS });
  const streaming = await page.window.fetch(STREAMING);
  assert.deepEqual(await streaming.json(), { from: 'network', url: STREAMING });
  assert.equal(page.sent.length, 3);
});

test('a failed or refused bundle leaves every card to fetch on its own', async () => {
  for (const bundle of [() => ({ status: 500 }), () => ({ status: 404 }), () => { throw new TypeError('offline'); }]) {
    const page = setup({ bundle });
    const answer = await page.window.fetch(PICKS);
    assert.deepEqual(await answer.json(), { from: 'network', url: PICKS });
    assert.equal(page.sent.length, 2);
  }
});

test('a write still drops what the bundle has not handed out', async () => {
  const page = setup();
  await page.window.fetch('/api/goals', { method: 'POST', body: '{}' });
  const answer = await page.window.fetch(PICKS);
  assert.deepEqual(await answer.json(), { from: 'network', url: PICKS });
});

test('a 204 answer is handed out without a body', async () => {
  const page = setup({ bundle: asked => ({ status: 200, lines: asked.map(a => ({ a, s: 204, t: '', b: '' })) }) });
  const answer = await page.window.fetch(PICKS);
  assert.equal(answer.status, 204);
  assert.equal(page.sent.length, 1);
});
