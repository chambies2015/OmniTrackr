const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const landing = fs.readFileSync(path.join(__dirname, '../app/static/public-landing.js'), 'utf8');

function el(props = {}) {
  const e = {
    attrs: {}, children: [], style: {}, hidden: false, className: '', textContent: '',
    setAttribute(k, v) { e.attrs[k] = String(v); }, getAttribute(k) { return e.attrs[k] ?? null; },
    hasAttribute(k) { return k in e.attrs; }, removeAttribute(k) { delete e.attrs[k]; },
    addEventListener() {}, appendChild(c) { e.children.push(c); c.parentNode = e; return c; },
    removeChild(c) { e.children.splice(e.children.indexOf(c), 1); return c; },
    get firstChild() { return e.children[0] || null; },
    insertBefore(c) { e.children.push(c); c.parentNode = e; return c; },
    ...props,
  };
  return e;
}

function setup(saved, stageSrcs = [], display = 'block') {
  const wall = el(), eyebrow = el(), title = el();
  const side = el({ hidden: true, querySelector: s => ({ '[data-auth-side-wall]': wall, '[data-auth-side-eyebrow]': eyebrow, '[data-auth-side-title]': title }[s] || null) });
  const slot = el();
  const dialog = el({ open: false, querySelector: s => (s === '[data-auth-dialog-slot]' ? slot : s === '[data-auth-side]' ? side : null) });
  dialog.showModal = () => { dialog.open = true; };
  const card = el(); const home = el(); home.appendChild(card);
  const register = el({ style: { display } });
  const stage = stageSrcs.map(src => el({ attrs: { src } }));
  const document = {
    addEventListener() {}, body: { style: {} },
    getElementById: id => ({ authDialog: dialog, registerForm: register }[id] || null),
    querySelector: s => (s === '.lp-auth__card' ? card : null),
    querySelectorAll: () => stage,
    createElement: () => el(),
  };
  const window = { OmniGuestList: { read: () => saved } };
  vm.runInContext(landing, vm.createContext({ document, window }));
  window.OmniAuthDialog.open();
  return { dialog, side, wall, title, eyebrow, register };
}

test('sign-up shows the side panel with stage covers when nothing is saved', () => {
  const ui = setup([], ['https://img.example/a.jpg', 'javascript:alert(1)', '/static/b.webp', 'https://img.example/a.jpg']);
  assert.equal(ui.dialog.attrs['data-side'], 'signup');
  assert.equal(ui.side.hidden, false);
  assert.equal(ui.side.attrs['data-saved'], '0');
  assert.deepEqual(ui.wall.children.map(t => t.children[0] && t.children[0].src), ['https://img.example/a.jpg', '/static/b.webp']);
  assert.match(ui.title.textContent, /in one library/);
});

test('saved titles fill the wall first and pad it with empty slots', () => {
  const ui = setup([{ kind: 'movie', slug: 'a', title: 'Alien', image: 'https://img.example/alien.jpg' }, { kind: 'book', slug: 'b', title: 'Babel' }]);
  assert.equal(ui.wall.children.length, 6);
  assert.equal(ui.wall.children[0].className, 'lp-auth-side__cover is-letter');
  assert.equal(ui.wall.children[0].textContent, 'B');
  assert.equal(ui.wall.children[1].children[0].src, 'https://img.example/alien.jpg');
  assert.match(ui.wall.children[5].className, /is-empty/);
  assert.equal(ui.eyebrow.textContent, 'Your list so far');
  assert.equal(ui.title.textContent, '2 titles saved, with room for everything else');
});

test('log in keeps the narrow pop-up without the panel', () => {
  const ui = setup([], ['https://img.example/a.jpg'], 'none');
  assert.equal(ui.dialog.attrs['data-side'], 'off');
  assert.equal(ui.side.hidden, true);
});
