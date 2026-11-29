// "December bingo" on the member home, December 1 to January 7: the member's card as a small grid (new squares
// lit, the line closest to done outlined) with one line about it, or an offer to start a card. The card itself
// lives on /holidays/bingo (bingo.js, app/bingo.py). Server text is only set as textContent.
(function () {
  'use strict';

  const REFRESH_GAP_MS = 30 * 1000;
  const CELLS = 25;
  const FREE = 12;
  const state = { epoch: 0, request: null, loadedAt: 0 };

  const $ = id => document.getElementById(id);
  const apiBase = () => (typeof API_BASE === 'string' ? API_BASE : '');
  const signedIn = () => (typeof hasStoredAuth === 'function' ? hasStoredAuth() : false);

  function fetchOptions(options = {}) {
    if (typeof authFetchOptions === 'function') return authFetchOptions(options);
    return { credentials: 'same-origin', ...options };
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function safePath(path) {
    return typeof path === 'string' && /^\/holidays\/bingo(?:#[a-z]+)?$/.test(path) ? path : '/holidays/bingo';
  }

  // One <li> per square, in reading order: filled, new since last look, or part of the closest line.
  function cells(data) {
    const mask = Number(data.mask) || (1 << FREE);
    const fresh = new Set(Array.isArray(data.fresh) ? data.fresh : []);
    const next = new Set(Array.isArray(data.closest) ? data.closest : []);
    const items = [];
    for (let position = 0; position < CELLS; position += 1) {
      const classes = ['bingo-home__cell'];
      if ((mask >> position) & 1) classes.push('bingo-home__cell--on');
      if (position === FREE) classes.push('bingo-home__cell--free');
      if (fresh.has(position)) classes.push('bingo-home__cell--new');
      if (next.has(position)) classes.push('bingo-home__cell--next');
      items.push(classes.join(' '));
    }
    return items;
  }

  function render(data) {
    const section = $('bingoHome');
    if (!section) return;
    if (!data || !data.show) {
      section.hidden = true;
      section.dataset.status = '';
      return;
    }
    $('bingoHomeTitle').textContent = data.title || 'Your December bingo card';
    $('bingoHomeLine').textContent = data.line || '';
    const grid = $('bingoHomeGrid');
    grid.replaceChildren();
    if (data.status !== 'offer') {
      for (const className of cells(data)) grid.appendChild(el('li', className));
    }
    grid.hidden = data.status === 'offer';
    const actions = $('bingoHomeActions');
    actions.replaceChildren();
    if (data.action) {
      const go = el('a', data.status === 'over' ? 'home-card__quiet' : 'home-card__go', data.action.label);
      go.href = safePath(data.action.path);
      actions.appendChild(go);
    }
    section.dataset.status = data.status || '';
    section.hidden = false;
    if (window.OmniHomeLayout && typeof window.OmniHomeLayout.schedule === 'function') window.OmniHomeLayout.schedule();
  }

  function refresh(force = false) {
    if (!signedIn()) return Promise.resolve();
    if (!force && state.request && Date.now() - state.loadedAt < REFRESH_GAP_MS) return state.request;
    const epoch = state.epoch;
    state.loadedAt = Date.now();
    const request = fetch(`${apiBase()}/api/bingo`, fetchOptions({ headers: { Accept: 'application/json' } }))
      .then(response => (response.ok ? response.json() : null))
      .then(data => { if (data && epoch === state.epoch && signedIn()) render(data); })
      .catch(() => { /* Optional card; the dashboard works without it. */ });
    state.request = request;
    return request;
  }

  function reset() {
    state.epoch += 1;
    state.request = null;
    state.loadedAt = 0;
    const section = $('bingoHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    ['bingoHomeGrid', 'bingoHomeActions'].forEach(id => $(id)?.replaceChildren());
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { safePath, cells, state };
  }
  if (typeof document === 'undefined') return;

  // The dashboard's first batch of cards can run before this deferred script, so ask once here too.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => refresh(), { once: true });
  else refresh();

  window.OmniBingoHome = { refresh, reset, render };
})();
