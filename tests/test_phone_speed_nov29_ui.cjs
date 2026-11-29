// Nov 29 2026: the homepage's poster wall loads lazily, and public-landing.js asks for the
// rest of the covers in the wall a screen shows once the page has loaded.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../app/static/public-landing.js'), 'utf8');

function cover(shown) {
  return { loading: 'lazy', getClientRects: () => (shown ? [{}] : []) };
}

function run({ still = false, complete = false, idle = true, stage = true } = {}) {
  const covers = [cover(true), cover(true), cover(false)];
  const winListeners = {};
  const idleCalls = [];
  const timers = [];
  const document = {
    readyState: complete ? 'complete' : 'interactive',
    addEventListener() {},
    querySelectorAll: () => [],
    querySelector: selector => (selector === '.lp-stage' && stage
      ? { querySelectorAll: s => (s === 'img[loading="lazy"]' ? covers.filter(c => c.loading === 'lazy') : []) }
      : null),
    getElementById: () => null,
    body: { style: {} },
  };
  const window = {
    addEventListener(name, fn) { winListeners[name] = fn; },
    matchMedia: query => ({ matches: query === '(prefers-reduced-motion: reduce)' ? still : false }),
    setTimeout(fn) { timers.push(fn); },
  };
  if (idle) window.requestIdleCallback = (fn, options) => idleCalls.push({ fn, options });
  vm.runInContext(script, vm.createContext({ document, window }));
  return { covers, winListeners, idleCalls, timers };
}

test('the wall waits for load, then asks for the covers the screen shows', () => {
  const ui = run();
  assert.equal(typeof ui.winListeners.load, 'function');
  assert.deepEqual(ui.covers.map(c => c.loading), ['lazy', 'lazy', 'lazy'], 'nothing before load');
  ui.winListeners.load();
  assert.equal(ui.idleCalls.length, 1);
  assert.equal(ui.idleCalls[0].options.timeout, 2000);
  ui.idleCalls[0].fn();
  // The hidden wall's copies (no box) stay lazy, so they are never fetched.
  assert.deepEqual(ui.covers.map(c => c.loading), ['eager', 'eager', 'lazy']);
});

test('a page that already loaded warms the wall straight away, with a timer where idle callbacks are missing', () => {
  const ui = run({ complete: true, idle: false });
  assert.equal(ui.winListeners.load, undefined);
  assert.equal(ui.timers.length, 1);
  ui.timers[0]();
  assert.deepEqual(ui.covers.map(c => c.loading), ['eager', 'eager', 'lazy']);
});

test('with reduced motion nothing drifts in, so covers out of view are never fetched', () => {
  const ui = run({ still: true });
  ui.winListeners.load();
  ui.idleCalls[0].fn();
  assert.deepEqual(ui.covers.map(c => c.loading), ['lazy', 'lazy', 'lazy']);
});

test('a homepage without the wall (the vortex fallback) is fine', () => {
  const ui = run({ stage: false });
  ui.winListeners.load();
  assert.doesNotThrow(() => ui.idleCalls[0].fn());
});
