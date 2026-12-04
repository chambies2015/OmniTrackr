// "Taste quiz" on the member home: new scores on the member's board, the board so far, or (over the
// holidays) an offer to make one. The quiz lives on /know-me (know-me.js, app/know_me.py). Server text
// is only set as textContent.
(function () {
  'use strict';

  const REFRESH_GAP_MS = 60 * 1000;
  const state = { epoch: 0, request: null, loadedAt: 0 };

  const $ = id => document.getElementById(id);
  const apiBase = () => (typeof API_BASE === 'string' ? API_BASE : '');
  const signedIn = () => (typeof hasStoredAuth === 'function' ? hasStoredAuth() : false);

  function fetchOptions(options = {}) {
    if (typeof authFetchOptions === 'function') return authFetchOptions(options);
    return { credentials: 'same-origin', ...options };
  }

  function safePath(path) {
    return typeof path === 'string' && /^\/know-me(?:#[a-z]+)?$/.test(path) ? path : '/know-me';
  }

  function render(data) {
    const section = $('knowMeHome');
    if (!section) return;
    if (!data || !data.show) {
      section.hidden = true;
      section.dataset.status = '';
      return;
    }
    $('knowMeHomeTitle').textContent = data.title || 'How well do they know your taste?';
    $('knowMeHomeLine').textContent = data.line || '';
    const actions = $('knowMeHomeActions');
    actions.replaceChildren();
    if (data.action) {
      const go = document.createElement('a');
      go.className = data.stage === 'board' ? 'home-card__quiet' : 'home-card__go';
      go.textContent = String(data.action.label || 'Open');
      go.href = safePath(data.action.path);
      actions.appendChild(go);
    }
    section.dataset.status = data.status || '';
    section.dataset.stage = data.stage || '';
    section.hidden = false;
    if (window.OmniHomeLayout && typeof window.OmniHomeLayout.schedule === 'function') window.OmniHomeLayout.schedule();
  }

  function refresh(force = false) {
    if (!signedIn()) return Promise.resolve();
    if (!force && state.request && Date.now() - state.loadedAt < REFRESH_GAP_MS) return state.request;
    const epoch = state.epoch;
    state.loadedAt = Date.now();
    const request = fetch(`${apiBase()}/api/know-me/home`, fetchOptions({ headers: { Accept: 'application/json' } }))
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
    const section = $('knowMeHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    $('knowMeHomeActions')?.replaceChildren();
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { safePath, render, state };
  }
  if (typeof document === 'undefined') return;

  // The dashboard's first batch of cards can run before this deferred script, so ask once here too.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => refresh(), { once: true });
  else refresh();

  window.OmniKnowMeHome = { refresh, reset, render };
})();
