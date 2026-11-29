// Nov 28 2026 sweep of the phone homepage: a save bar fixed to the bottom of the screen must not
// hide the tile that was just tapped, or whatever keyboard focus moves to.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

function setup({ viewport = 568, barHeight = 121, barShown = false, position = 'fixed', reduced = false, observer = true } = {}) {
  const store = new Map();
  global.localStorage = {
    getItem: key => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: key => store.delete(key),
  };
  const bar = {
    hidden: !barShown,
    getBoundingClientRect() { return this.hidden ? { top: 0, bottom: 0, height: 0 } : { top: viewport - barHeight, bottom: viewport, height: barHeight }; },
  };
  const makeTile = (top, height = 163) => ({
    dataset: { guestKind: 'tv', guestSlug: 'andor-2022', guestTitle: 'Andor' },
    attrs: {},
    setAttribute(name, value) { this.attrs[name] = value; },
    querySelector: () => null,
    closest() { return this; },
    getBoundingClientRect: () => ({ top, bottom: top + height, height }),
  });
  const tiles = [];
  const listeners = {};
  const rootStyle = { scrollPaddingBottom: '' };
  const bodyStyle = { paddingBottom: '' };
  global.document = {
    readyState: 'complete',
    documentElement: { dataset: {}, style: rootStyle },
    body: { style: bodyStyle, appendChild() {} },
    querySelector: selector => (selector === '[data-guest-bar]' ? bar : null),
    querySelectorAll: selector => {
      if (selector === '[data-guest-bar]') return [bar];
      if (selector.startsWith('[data-guest-kind]')) return tiles;
      return [];
    },
    addEventListener(type, fn) { listeners[type] = fn; },
    dispatchEvent() {},
    createElement: () => ({ setAttribute() {}, remove() {}, textContent: '' }),
  };
  const scrolls = [];
  const observed = [];
  global.window = {
    innerHeight: viewport,
    reportFunnelEvent() {},
    getComputedStyle: element => (element === bar ? { position } : { paddingBottom: '0px' }),
    scrollBy: options => scrolls.push(options),
    matchMedia: query => ({ matches: reduced && query.includes('reduce') }),
    addEventListener() {},
  };
  if (observer) {
    window.ResizeObserver = function (callback) { this.observe = element => observed.push({ element, callback }); };
  }
  global.CustomEvent = undefined;
  global.setTimeout = () => 0;
  delete require.cache[require.resolve('../app/static/guest-list.js')];
  const api = require(path.join(__dirname, '../app/static/guest-list.js'));
  const tap = tile => listeners.click({ target: tile });
  return { api, bar, makeTile, tiles, tap, scrolls, observed, rootStyle, bodyStyle };
}

test('the first tap on a cover just above the fold scrolls it clear of the bar it opened', () => {
  const page = setup();
  const cover = page.makeTile(405);  // 320x568: the cover row ends at 568, the bar starts at 447
  page.tiles.push(cover);
  page.tap(cover);
  assert.equal(page.bar.hidden, false);
  assert.equal(page.scrolls.length, 1);
  assert.equal(page.scrolls[0].top, 568 - 447 + 12);
  assert.equal(page.scrolls[0].behavior, 'smooth');
  // Keyboard focus keeps the bar's height (and room for an outline) free too.
  assert.equal(page.rootStyle.scrollPaddingBottom, '133px');
  // The page can scroll its footer out from under the bar.
  assert.equal(page.bodyStyle.paddingBottom, '133px');
});

test('a tile well above the bar, or one near the top of the screen, stays where it is', () => {
  const page = setup();
  const high = page.makeTile(120);
  page.tiles.push(high);
  page.tap(high);
  assert.equal(page.scrolls.length, 0);
  // Near the top: scrolling would push it under the header, so it doesn't move.
  const tall = setup({ viewport: 400 });
  const top = tall.makeTile(60, 300);
  tall.tiles.push(top);
  tall.tap(top);
  assert.equal(tall.scrolls.length, 0);
});

test('reduced motion jumps instead of gliding', () => {
  const page = setup({ reduced: true });
  const cover = page.makeTile(405);
  page.tiles.push(cover);
  page.tap(cover);
  assert.equal(page.scrolls[0].behavior, 'auto');
});

test('emptying the list gives the space back', () => {
  const page = setup();
  const cover = page.makeTile(405);
  page.tiles.push(cover);
  page.tap(cover);
  assert.equal(page.rootStyle.scrollPaddingBottom, '133px');
  page.tap(cover);  // second tap takes it off the list, and the bar hides
  assert.equal(page.bar.hidden, true);
  assert.equal(page.rootStyle.scrollPaddingBottom, '');
  assert.equal(page.bodyStyle.paddingBottom, '');
});

test('a bar that is not fixed to the screen needs no room kept', () => {
  const page = setup({ position: 'sticky' });
  const cover = page.makeTile(405);
  page.tiles.push(cover);
  page.tap(cover);
  assert.equal(page.scrolls.length, 0);
  assert.equal(page.rootStyle.scrollPaddingBottom, '');
});

test('the bar is measured again when it changes size', () => {
  const page = setup();
  assert.equal(page.observed.length, 1);
  assert.equal(page.observed[0].element, page.bar);
  page.bar.hidden = false;
  page.observed[0].callback();
  assert.equal(page.rootStyle.scrollPaddingBottom, '133px');
});
