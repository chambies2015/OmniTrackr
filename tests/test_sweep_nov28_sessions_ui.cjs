// Nov 28 2026 session sweep: what the library page and the site header do when a
// session ends while they are open (in this tab or another one).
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

function library({ publicShell = false, mainShown = true, answer = 200, ask = true } = {}) {
  const elements = new Map();
  const listeners = new Map();
  const requests = [];
  const context = { textContent: '' };
  const get = id => {
    if (id === 'mainContainer' && publicShell) return null;
    if (!elements.has(id)) {
      elements.set(id, { id, style: {}, dataset: {}, value: '', textContent: '', reset() {}, focus() {}, addEventListener() {} });
    }
    return elements.get(id);
  };
  if (!publicShell) get('mainContainer').style.display = mainShown ? 'block' : 'none';
  const local = new Map([['omnitrackr_user', '{"id":7,"username":"reader"}']]);
  const location = { protocol: 'https:', origin: 'https://omnitrackr.xyz', pathname: '/', search: '', hash: '',
    reloads: 0, assign() {}, reload() { this.reloads += 1; } };
  const sandbox = vm.createContext({
    URLSearchParams, AbortController, console, location,
    confirm: () => { sandbox.asked = (sandbox.asked || 0) + 1; return ask; },
    document: {
      readyState: 'loading',
      documentElement: { dataset: publicShell ? { publicShell: 'true' } : {}, classList: { add() {} } },
      getElementById: get, addEventListener() {},
      querySelector: selector => (selector === '.auth-container .auth-context' ? context : { scrollIntoView() {} }),
    },
    localStorage: storage(local), sessionStorage: storage(new Map()),
    fetch: async (url, options) => { requests.push({ url, options }); return { ok: answer === 200, status: answer, json: async () => ({}) }; },
    setTimeout: () => 0, clearTimeout() {},
    addEventListener: (name, callback) => listeners.set(name, callback),
    history: { replaceState() {} },
  });
  sandbox.window = sandbox;
  vm.runInContext(authSource, sandbox);
  sandbox.revealAuthCard = () => {};
  return { sandbox, elements, listeners, requests, location, local, context };
}

test('a session that ends while the library is open says so above the log-in form', async () => {
  const h = library({ answer: 401 });
  await assert.rejects(h.sandbox.authenticatedFetch('/movies/'), /Session expired/);
  assert.equal(h.elements.get('landingPage').style.display, 'block');
  assert.equal(h.elements.get('mainContainer').style.display, 'none');
  assert.equal(h.elements.get('loginForm').style.display, 'block');
  assert.equal(h.elements.get('registerForm').style.display, 'none');
  assert.equal(h.context.textContent, 'You were signed out on this browser. Log in to get back to your library.');
  assert.equal(h.local.has('omnitrackr_user'), false);
});

test('the 30-second notification check leaves the log-in card where the person is', async () => {
  const h = library({ answer: 401 });
  await assert.rejects(h.sandbox.authenticatedFetch('/notifications/count'), /Session expired/);
  // They logged in with the password and now see the code box, with an error under it.
  h.sandbox.showTwoFactorForm(false);
  h.elements.get('authError').textContent = "That code didn't work.";
  assert.equal(h.elements.get('twoFactorForm').style.display, 'block');
  // The next check finds nobody signed in in this tab.
  await assert.rejects(h.sandbox.authenticatedFetch('/notifications/count'), /Not authenticated/);
  assert.equal(h.elements.get('twoFactorForm').style.display, 'block');
  assert.equal(h.elements.get('loginForm').style.display, 'none');
  assert.equal(h.elements.get('authError').textContent, "That code didn't work.");
});

test('logging out after deactivating does not ask a second time', async () => {
  const h = library({ ask: false });
  await h.sandbox.logout();
  assert.equal(h.sandbox.asked, 1);
  assert.equal(h.requests.length, 0);  // Cancel keeps the session.
  await h.sandbox.logout({ ask: false });
  assert.equal(h.sandbox.asked, 1);
  assert.equal(h.requests.at(-1).url, '/auth/logout');
  assert.equal(h.location.reloads, 1);
});

test('an open library tab reloads when another tab logs out or switches account', () => {
  const user = '{"id":7,"username":"reader"}';
  const cases = [
    [{ key: 'omnitrackr_user', oldValue: user, newValue: null }, 1],
    [{ key: null, oldValue: null, newValue: null }, 1],
    [{ key: 'omnitrackr_user', oldValue: user, newValue: '{"id":8,"username":"someone"}' }, 1],
    // The same member's details changing (a new username) is not a different session.
    [{ key: 'omnitrackr_user', oldValue: user, newValue: '{"id":7,"username":"renamed"}' }, 0],
    // Signing in where nobody was signed in: this tab shows the log-in card and keeps it.
    [{ key: 'omnitrackr_user', oldValue: null, newValue: user }, 0],
    [{ key: 'omnitrackr_token', oldValue: 'legacy', newValue: null }, 0],
    [{ key: 'omnitrackr_theme', oldValue: 'dark', newValue: 'light' }, 0],
  ];
  for (const [event, reloads] of cases) {
    const h = library();
    h.listeners.get('storage')(event);
    assert.equal(h.location.reloads, reloads, JSON.stringify(event));
  }
});

test('the homepage and a library tab already showing the log-in card stay put', () => {
  const removed = { key: 'omnitrackr_user', oldValue: '{"id":7}', newValue: null };
  for (const options of [{ publicShell: true }, { mainShown: false }]) {
    const h = library(options);
    h.listeners.get('storage')(removed);
    assert.equal(h.location.reloads, 0, JSON.stringify(options));
  }
});

function headerPage() {
  const local = new Map([['omnitrackr_user', '{"id":1}']]);
  const links = [{ hidden: true }, { hidden: true }];
  const classes = new Set(['site-header']);
  const head = {
    classList: { add: name => classes.add(name), remove: name => classes.delete(name) },
    querySelectorAll: () => links,
  };
  // The guest bar starts hidden (it shows once something is saved); "Log in" starts visible.
  const logIn = { hidden: false };
  const guestBar = { hidden: true };
  const listeners = new Map();
  const document = {
    documentElement: { dataset: {} },
    body: { dataset: {} },
    querySelectorAll: selector => (selector === '.site-header' ? [head] : selector === '[data-guest-only]' ? [logIn, guestBar] : []),
    querySelector: selector => (selector === '.site-header.is-member' && classes.has('is-member') ? head : null),
    addEventListener() {},
  };
  const window = {
    localStorage: storage(local), sessionStorage: storage(new Map()),
    matchMedia: () => ({ matches: false }), location: { pathname: '/browse' },
    addEventListener: (name, callback) => listeners.set(name, callback),
  };
  vm.runInContext(navSource, vm.createContext({ window, document, navigator: {}, console }));
  return { local, links, classes, logIn, guestBar, listeners };
}

test('public pages put Log in back after logging out in another tab', () => {
  const page = headerPage();
  assert.ok(page.classes.has('is-member') && page.logIn.hidden && page.links.every(link => !link.hidden));
  page.listeners.get('storage')({ key: 'omnitrackr_user' });  // still signed in: nothing changes
  assert.ok(page.classes.has('is-member'));
  page.local.delete('omnitrackr_user');
  page.listeners.get('storage')({ key: 'omnitrackr_user' });
  assert.ok(!page.classes.has('is-member'));
  assert.equal(page.logIn.hidden, false);
  assert.ok(page.links.every(link => link.hidden));
  assert.equal(page.guestBar.hidden, true, 'only what the member swap hid comes back');
});

test('a page brought back by the back button after logging out shows Log in', () => {
  const page = headerPage();
  page.local.delete('omnitrackr_user');
  page.listeners.get('pageshow')({ persisted: false });
  assert.ok(page.classes.has('is-member'));
  page.listeners.get('pageshow')({ persisted: true });
  assert.ok(!page.classes.has('is-member') && page.logIn.hidden === false);
});
