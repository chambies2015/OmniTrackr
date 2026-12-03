// Phones (Nov 28 2026): homepage runs of cards scroll sideways; public-landing.js draws a bar
// under each and makes a scrolling run keyboard-focusable with its section's heading as a label.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../app/static/public-landing.js'), 'utf8');

function element(tag, props = {}) {
  const el = {
    tagName: tag, attrs: {}, children: [], style: {}, hidden: false, listeners: {}, parentNode: null,
    setAttribute(k, v) { el.attrs[k] = String(v); },
    getAttribute(k) { return k in el.attrs ? el.attrs[k] : null; },
    hasAttribute(k) { return k in el.attrs; },
    removeAttribute(k) { delete el.attrs[k]; },
    appendChild(child) { el.children.push(child); child.parentNode = el; return child; },
    addEventListener(name, fn) { el.listeners[name] = fn; },
    closest: () => null,
    querySelector: () => null,
    ...props,
  };
  return el;
}

function setup({matches = true, scrollWidth = 1200, clientWidth = 360, ul = false} = {}) {
  const heading = element('H2', {textContent: '  What your\n library can do '});
  const section = element('SECTION', {querySelector: s => (s === 'h2' ? heading : null)});
  const inserted = [];
  const rail = element(ul ? 'UL' : 'DIV', {
    scrollWidth, clientWidth, scrollLeft: 0,
    closest: s => (s === 'section' ? section : null),
    insertAdjacentElement(where, node) { inserted.push([where, node]); },
  });
  const media = {matches, listeners: [], addEventListener(name, fn) { media.listeners.push(fn); }};
  const winListeners = {};
  const document = {
    addEventListener() {},
    querySelectorAll: s => (s.includes('.lp-tour') ? [rail] : []),
    createElement: tag => element(tag.toUpperCase()),
    getElementById: () => null,
    body: {style: {}},
  };
  const window = {
    matchMedia: query => { assert.equal(query, '(max-width: 640px)'); return media; },
    addEventListener(name, fn) { winListeners[name] = fn; },
  };
  vm.runInContext(script, vm.createContext({document, window}));
  return {rail, inserted, media, winListeners};
}

test('a run wider than the phone gets a bar, focus and its heading as a label', () => {
  const {rail, inserted} = setup();
  assert.equal(inserted.length, 1);
  const [where, bar] = inserted[0];
  assert.equal(where, 'afterend');
  assert.equal(bar.className, 'lp-railbar');
  assert.equal(bar.getAttribute('aria-hidden'), 'true');
  assert.equal(bar.hidden, false);
  assert.equal(rail.getAttribute('tabindex'), '0');
  assert.equal(rail.getAttribute('role'), 'group');
  assert.equal(rail.getAttribute('aria-label'), 'What your library can do');
  assert.equal(bar.children[0].style.width, '30.00%');
  assert.equal(bar.children[0].style.left, '0.00%');
});

test('the bar follows the scroll', () => {
  const {rail, inserted} = setup();
  const thumb = inserted[0][1].children[0];
  rail.scrollLeft = 840;  // all the way along
  rail.listeners.scroll();
  assert.equal(thumb.style.left, '70.00%');
});

test('a list keeps its list role', () => {
  const {rail} = setup({ul: true});
  assert.equal(rail.getAttribute('role'), null);
  assert.equal(rail.getAttribute('aria-label'), 'What your library can do');
});

test('wide screens get no bar and no extra tab stop', () => {
  const {rail, inserted} = setup({matches: false});
  assert.equal(inserted[0][1].hidden, true);
  assert.equal(rail.getAttribute('tabindex'), null);
  assert.equal(rail.getAttribute('aria-label'), null);
});

test('turning the phone sideways takes the tab stop and label away again', () => {
  const {rail, inserted, media} = setup();
  media.matches = false;
  media.listeners.forEach(fn => fn());
  assert.equal(inserted[0][1].hidden, true);
  assert.equal(rail.getAttribute('tabindex'), null);
  assert.equal(rail.getAttribute('aria-label'), null);
  assert.equal(rail.getAttribute('role'), null);
});

// ---------------------------------------------------------------- Start your library on phones
// The hero's covers already show the most-tracked mix, so on a phone the picks grid opens on a
// format, and follows the format of covers tapped in the hero until a chip is pressed.
function loadShelf({phone = true, heroCovers = true} = {}) {
  const attrs = () => ({});
  const chip = filter => {
    const el = {dataset: {picksFilter: filter}, attrs: attrs(), listeners: {},
      setAttribute(k, v) { el.attrs[k] = String(v); }, addEventListener(name, fn) { el.listeners[name] = fn; }};
    return el;
  };
  const chips = ['top', 'movie', 'anime'].map(chip);
  const tile = (kind, top) => ({dataset: {picksKind: kind}, hidden: !top, hasAttribute: name => name === 'data-picks-top' && top});
  const tiles = [tile('movie', true), tile('anime', true), tile('movie', false), tile('anime', false)];
  const classes = new Set();
  const grid = {classList: {toggle: (name, on) => (on ? classes.add(name) : classes.delete(name))},
    querySelectorAll: () => tiles};
  const docListeners = [];
  global.document = {
    readyState: 'complete',
    querySelectorAll: s => (s === '[data-picks-filter]' ? chips : []),
    querySelector: s => (s === '.lp-picks__grid' ? grid : s === '.lp-quick__art' && heroCovers ? {} : null),
    addEventListener: (name, fn) => { if (name === 'click') docListeners.push(fn); },
    getElementById: () => null,
  };
  const reported = [];
  global.window = {matchMedia: () => ({matches: phone}), reportFunnelEvent: name => reported.push(name), addEventListener() {}};
  delete require.cache[require.resolve('../app/static/home-shelf.js')];
  require(path.join(__dirname, '../app/static/home-shelf.js'));
  const tapHero = kind => {
    const pick = {dataset: {guestKind: kind}};
    docListeners.forEach(fn => fn({target: {closest: s => (s === '.lp-quick__pick' ? pick : null)}}));
  };
  return {chips, tiles, classes, tapHero, reported};
}

test('on a phone the picks open on the first format, without counting it as a filter', () => {
  const {chips, tiles, classes, reported} = loadShelf();
  assert.deepEqual(chips.map(c => c.attrs['aria-pressed']), ['false', 'true', 'false']);
  assert.deepEqual(tiles.map(t => t.hidden), [false, true, false, true]);
  assert.ok(classes.has('is-filtered'));
  assert.deepEqual(reported, []);
});

test('a cover tapped up top turns the grid to its format until a chip is pressed', () => {
  const {chips, tiles, tapHero} = loadShelf();
  tapHero('anime');
  assert.equal(chips[2].attrs['aria-pressed'], 'true');
  assert.deepEqual(tiles.map(t => t.hidden), [true, false, true, false]);
  tapHero('book');  // no chip for books: stays put
  assert.equal(chips[2].attrs['aria-pressed'], 'true');
  chips[0].listeners.click();
  tapHero('movie');  // the visitor chose; the hero no longer steers
  assert.equal(chips[0].attrs['aria-pressed'], 'true');
});

test('wide screens and pages without hero covers keep Most tracked first', () => {
  for (const options of [{phone: false}, {heroCovers: false}]) {
    const {chips} = loadShelf(options);
    assert.deepEqual(chips.map(c => c.attrs['aria-pressed']), [undefined, undefined, undefined]);
  }
});
