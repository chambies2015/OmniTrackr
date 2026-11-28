// A member whose 30-day session ran out still has the signed-in hint in browser storage.
// The guest homepage must not swap "Log in" for "My library" (which points back at the
// same page); it asks the server and opens the log-in card instead.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const authSource = fs.readFileSync(path.join(__dirname, '../app/static/auth.js'), 'utf8');
const navSource = fs.readFileSync(path.join(__dirname, '../app/static/site-nav.js'), 'utf8');

function storage(map) {
  return {
    getItem: key => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: key => map.delete(key),
  };
}

function header() {
  const links = [{ hidden: true }, { hidden: true }];
  const classes = new Set(['site-header']);
  return {
    links,
    classes,
    classList: { add: name => classes.add(name) },
    querySelectorAll: () => links,
  };
}

function loadNav({ publicShell = false, hint = true } = {}) {
  const local = new Map(hint ? [['omnitrackr_user', '{"id":1}']] : []);
  const head = header();
  const guestOnly = [{ hidden: false }];
  const document = {
    documentElement: { dataset: publicShell ? { publicShell: 'true' } : {} },
    body: { dataset: {} },
    querySelectorAll: selector => (selector === '.site-header' ? [head] : selector === '[data-guest-only]' ? guestOnly : []),
    querySelector: () => null,
    addEventListener() {},
  };
  const window = {
    localStorage: storage(local), sessionStorage: storage(new Map()),
    matchMedia: () => ({ matches: false }), location: { pathname: '/' },
  };
  const context = vm.createContext({ window, document, navigator: {}, console });
  vm.runInContext(navSource, context);
  return { window, head, guestOnly };
}

test('on public pages a stored hint swaps in My library', () => {
  const { head, guestOnly } = loadNav();
  assert.ok(head.classes.has('is-member'));
  assert.ok(head.links.every(link => link.hidden === false));
  assert.equal(guestOnly[0].hidden, true);
});

test('on the guest homepage the hint alone leaves Log in showing', () => {
  const { window, head, guestOnly } = loadNav({ publicShell: true });
  assert.ok(!head.classes.has('is-member'));
  assert.ok(head.links.every(link => link.hidden === true));
  assert.equal(guestOnly[0].hidden, false);
  // auth.js calls this once the server says the session is still alive.
  window.OmniMemberHeader();
  assert.ok(head.classes.has('is-member'));
  assert.ok(head.links.every(link => link.hidden === false));
});

function loadAuth({ local = new Map(), reply, hash = '', search = '' } = {}) {
  const requests = [];
  const elements = new Map();
  const get = id => {
    if (id === 'mainContainer') return null;
    if (!elements.has(id)) elements.set(id, { id, style: {}, dataset: {}, value: '', textContent: '', reset() {}, focus() {}, addEventListener() {} });
    return elements.get(id);
  };
  const context = vm.createContext({
    URLSearchParams, AbortController, console,
    location: { protocol: 'https:', origin: 'https://omnitrackr.xyz', pathname: '/', search, hash, assign() {} },
    document: {
      readyState: 'loading', documentElement: { dataset: { publicShell: 'true' }, classList: { add() {} } },
      getElementById: get, addEventListener() {}, querySelector: () => ({ scrollIntoView() {} }),
    },
    localStorage: storage(local), sessionStorage: storage(new Map()),
    fetch: (url, options) => { requests.push({ url, options }); return reply(url); },
    setTimeout: () => 0, clearTimeout() {}, addEventListener() {}, history: { replaceState() {} },
  });
  context.window = context;
  vm.runInContext(authSource, context);
  const calls = [];
  context.setupAuthHandlers = () => {};
  context.showAuthModal = () => calls.push('auth');
  context.showLoginForm = scroll => calls.push(`login:${scroll === undefined ? 'reveal' : scroll}`);
  context.showRegisterForm = () => calls.push('register');
  context.setAuthContext = text => calls.push(`context:${text}`);
  context.OmniMemberHeader = () => calls.push('member-header');
  return { context, requests, calls, local };
}

const HINT = () => new Map([['omnitrackr_user', '{"id":7,"username":"reader"}'], ['omnitrackr_token', 'legacy']]);
const settle = () => new Promise(resolve => setImmediate(resolve));

test('an ended session is forgotten and the log-in card opens with a reason', async () => {
  const h = loadAuth({ local: HINT(), reply: async () => ({ ok: false, status: 401 }) });
  h.context.initAuth();
  await settle();
  assert.deepEqual(h.requests.map(r => r.url), ['/account/me']);
  assert.equal(h.requests[0].options.credentials, 'same-origin');
  assert.equal(h.requests[0].options.cache, 'no-store');
  assert.equal(h.local.get('omnitrackr_user'), undefined);
  assert.equal(h.local.get('omnitrackr_token'), undefined);
  assert.equal(h.local.get('omnitrackr_known_member'), '1');
  assert.ok(h.calls.includes('login:reveal'));
  assert.ok(h.calls.some(call => call.startsWith('context:You were signed out')));
  assert.ok(!h.calls.includes('member-header'));
});

test('a live session (a cached copy of the guest page) gets My library back', async () => {
  const h = loadAuth({ local: HINT(), reply: async () => ({ ok: true, status: 200, json: async () => ({ id: 7 }) }) });
  h.context.initAuth();
  await settle();
  assert.ok(h.calls.includes('member-header'));
  assert.equal(h.local.get('omnitrackr_user'), '{"id":7,"username":"reader"}');
  assert.ok(!h.calls.includes('login:reveal'));
});

test('a failed check keeps the hint and leaves the page as it was', async () => {
  for (const reply of [async () => ({ ok: false, status: 503 }), async () => { throw new Error('offline'); }]) {
    const h = loadAuth({ local: HINT(), reply });
    h.context.initAuth();
    await settle();
    assert.equal(h.local.get('omnitrackr_user'), '{"id":7,"username":"reader"}');
    assert.ok(!h.calls.includes('login:reveal'));
    assert.ok(!h.calls.includes('member-header'));
  }
});

test('a sign-up link still opens the sign-up form after the session ended', async () => {
  const h = loadAuth({ local: HINT(), hash: '#signup', reply: async () => ({ ok: false, status: 401 }) });
  h.context.initAuth();
  await settle();
  assert.ok(h.calls.includes('register'));
  assert.ok(!h.calls.includes('login:reveal'));
  assert.equal(h.local.get('omnitrackr_user'), undefined);
});

test('visitors with nothing stored never ask the server', async () => {
  const h = loadAuth({ reply: async () => { throw new Error('should not be called'); } });
  h.context.initAuth();
  await settle();
  assert.equal(h.requests.length, 0);
});
