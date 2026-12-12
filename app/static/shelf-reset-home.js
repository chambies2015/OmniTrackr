// "Shelf reset" on the member home: offers to sort the titles that stopped or never started, keeps a reset
// that's part-way in view, then counts down the month's picks. The page is /shelf-reset (shelf-reset.js,
// app/shelf_reset.py). Server text is only set as textContent.
(function () {
  'use strict';

  const REFRESH_GAP_MS = 60 * 1000;
  const HIDE_KEY = 'omnitrackr_shelf_reset_hidden';
  const HIDE_DAYS = 21;
  const FORMATS = new Set(['movies', 'tv-shows', 'anime', 'video-games', 'music', 'books', 'manga', 'podcasts', 'audiobooks']);
  const EYEBROWS = {
    offer: 'New year, shorter list', quiet: 'Shelf reset', going: 'Shelf reset · part-way',
    picks: "This month's picks", all: "This month's picks", over: 'Shelf reset · how it went',
  };
  const TITLES = {
    offer: 'Sort your loose ends', quiet: 'Sort your loose ends', going: 'Carry on sorting',
    picks: 'Finish what you picked', all: 'Every pick finished', over: 'Your month is up',
  };
  const state = { epoch: 0, request: null, loadedAt: 0 };

  const $ = id => document.getElementById(id);
  const apiBase = () => (typeof API_BASE === 'string' ? API_BASE : '');
  const signedIn = () => (typeof hasStoredAuth === 'function' ? hasStoredAuth() : false);

  function fetchOptions(options = {}) {
    if (typeof authFetchOptions === 'function') return authFetchOptions(options);
    return { credentials: 'same-origin', ...options };
  }

  function safeImage(url) {
    return typeof url === 'string' && /^https:\/\/[^\s"'<>]+$/.test(url) && url.length <= 1000 ? url : null;
  }

  function hiddenUntil() {
    try { return Number(localStorage.getItem(HIDE_KEY)) || 0; } catch (error) { return 0; }
  }

  function hide() {
    try { localStorage.setItem(HIDE_KEY, String(Date.now() + HIDE_DAYS * 86400000)); } catch (error) { /* private mode */ }
    const section = $('shelfResetHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    if (window.OmniHomeLayout && typeof window.OmniHomeLayout.schedule === 'function') window.OmniHomeLayout.schedule();
  }

  function covers(list) {
    const box = $('shelfResetHomeCovers');
    if (!box) return;
    box.replaceChildren();
    (Array.isArray(list) ? list : []).slice(0, 5).forEach(entry => {
      const cover = document.createElement('span');
      cover.className = 'sr-home__cover';
      if (entry && entry.done) cover.classList.add('is-done');
      cover.dataset.format = FORMATS.has(entry && entry.category) ? entry.category : '';
      const src = safeImage(entry && entry.image);
      if (src) {
        const img = document.createElement('img');
        img.src = src; img.alt = ''; img.loading = 'lazy'; img.decoding = 'async'; img.referrerPolicy = 'no-referrer';
        cover.appendChild(img);
      } else {
        cover.textContent = String((entry && entry.title) || '?').slice(0, 1).toUpperCase();
      }
      box.appendChild(cover);
    });
    box.hidden = !box.childElementCount;
  }

  function render(data) {
    const section = $('shelfResetHome');
    if (!section) return;
    const status = data && data.show ? String(data.status || '') : '';
    const hideable = status === 'offer' || status === 'quiet' || status === 'over';
    if (!status || !(status in TITLES) || (hideable && hiddenUntil() > Date.now())) {
      section.hidden = true;
      section.dataset.status = '';
      return;
    }
    $('shelfResetHomeEyebrow').textContent = EYEBROWS[status];
    $('shelfResetHomeTitle').textContent = TITLES[status];
    $('shelfResetHomeLine').textContent = String(data.line || '');
    covers(data.covers);
    const actions = $('shelfResetHomeActions');
    actions.replaceChildren();
    const go = document.createElement('a');
    go.className = status === 'over' ? 'home-card__quiet' : 'home-card__go';
    go.textContent = String((data.action && data.action.label) || 'Open');
    go.href = '/shelf-reset';
    actions.appendChild(go);
    if (hideable) {
      const later = document.createElement('button');
      later.type = 'button';
      later.className = 'home-card__quiet';
      later.textContent = status === 'over' ? 'Hide' : 'Not now';
      later.addEventListener('click', hide);
      actions.appendChild(later);
    }
    section.dataset.status = status;
    section.hidden = false;
    if (window.OmniHomeLayout && typeof window.OmniHomeLayout.schedule === 'function') window.OmniHomeLayout.schedule();
  }

  function refresh(force = false) {
    if (!signedIn()) return Promise.resolve();
    if (!force && state.request && Date.now() - state.loadedAt < REFRESH_GAP_MS) return state.request;
    const epoch = state.epoch;
    state.loadedAt = Date.now();
    const request = fetch(`${apiBase()}/api/shelf-reset/home`, fetchOptions({ headers: { Accept: 'application/json' } }))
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
    const section = $('shelfResetHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    $('shelfResetHomeActions')?.replaceChildren();
    $('shelfResetHomeCovers')?.replaceChildren();
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { safeImage, render, state };
  }
  if (typeof document === 'undefined') return;

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => refresh(), { once: true });
  else refresh();

  window.OmniShelfResetHome = { refresh, reset, render };
})();
