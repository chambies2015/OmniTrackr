// Nov 30 2026 account sweep: the "already registered" message sits under the email box,
// a deactivated account's log-in says where the button is, and "Reactivate account"
// opens the library instead of asking for the password a second time.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../app/static/auth.js'), 'utf8');

function setup(replies = []) {
  const elements = new Map();
  const requests = [];
  function el(id, props = {}) {
    const node = {
      id, style: {}, dataset: {}, value: '', textContent: '', innerHTML: '', hidden: false, attrs: {}, listeners: {}, children: [],
      setAttribute(k, v) { this.attrs[k] = String(v); },
      getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(type, fn) { this.listeners[type] = fn; },
      appendChild(child) { this.children.push(child); elements.set(child.id, child); return child; },
      focus() {},
      querySelector: () => null,
      querySelectorAll: () => [],
      ...props,
    };
    elements.set(id, node);
    return node;
  }
  const document = {
    readyState: 'loading', title: '', documentElement: { dataset: { publicShell: 'true' } },
    addEventListener() {},
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => el(`node${elements.size}`),
    getElementById(id) {
      if (elements.has(id)) return elements.get(id);
      // The reactivate box is made by showReactivateOption, and its button by innerHTML.
      if (id === 'reactivateContainer') return null;
      return el(id);
    },
  };
  const location = { pathname: '/', search: '', assign() {} };
  const context = vm.createContext({
    URLSearchParams, location, document, Blob: function Blob() {},
    navigator: { sendBeacon: () => true },
    window: { location, history: { replaceState() {} } },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    fetch: async (url, options) => {
      requests.push({ url, options });
      const reply = replies.shift() || { ok: true, status: 200, body: {} };
      return { ok: reply.ok, status: reply.status, json: async () => reply.body };
    },
    setTimeout: () => 0,
  });
  vm.runInContext(source, context);
  return { context, elements, requests, el, $: id => document.getElementById(id) };
}

test('a sign-up answer goes under the box it names first', () => {
  const { context } = setup();
  assert.equal(context.signupFieldFor('Email already registered. Log in, or reset your password if you forgot it.'), 'registerEmail');
  assert.equal(context.signupFieldFor("Your password shouldn't be your username or email."), 'registerPassword');
  assert.equal(context.signupFieldFor('Username already taken. Try adding a number or a word.'), 'registerUsername');
  assert.equal(context.signupFieldFor('Something went wrong'), null);
});

test('a deactivated log-in offers the button and says where it is', async () => {
  const s = setup([{ ok: false, status: 403, body: { detail: 'Account is deactivated.' } }]);
  s.el('loginForm');
  await assert.rejects(s.context.login('Reader', 'long enough phrase'), error => {
    assert.match(error.message, /^Account is deactivated\. Press "Reactivate account" below/);
    return true;
  });
  assert.equal(s.$('reactivateContainer').style.display, 'block');

  const t = setup([{ ok: false, status: 403, body: { detail: 'This account is deactivated. Press Reactivate account to bring it back (you have 12 days left).' } }]);
  t.el('loginForm');
  await assert.rejects(t.context.login('Reader', 'long enough phrase'), error => {
    assert.equal(error.message, 'This account is deactivated. Press Reactivate account to bring it back (you have 12 days left).');
    return true;
  });
});

test('Reactivate account logs straight in with the password just typed', async () => {
  const s = setup([
    { ok: true, status: 200, body: { id: 3, username: 'Reader' } },
    { ok: true, status: 200, body: { two_factor_required: true } },
  ]);
  s.el('reactivateContainer');
  s.el('reactivateBtn', { textContent: 'Reactivate account', disabled: false });
  s.el('loginPassword', { value: 'long enough phrase' });
  await s.context.reactivateAccount('reader', 'long enough phrase');
  assert.equal(s.requests.length, 2);
  assert.match(s.requests[0].url, /\/auth\/reactivate$/);
  assert.match(s.requests[1].url, /\/auth\/login$/);
  assert.equal(s.requests[1].options.body.get('username'), 'reader');
  assert.equal(s.requests[1].options.body.get('password'), 'long enough phrase');
  assert.equal(s.$('reactivateContainer').style.display, 'none');
  assert.equal(s.$('reactivateBtn').disabled, false);
});
