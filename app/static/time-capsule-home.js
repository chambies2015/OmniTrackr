// "Time capsule" on the member home: a capsule that opened and hasn't been read, the next sealed one's countdown,
// or an offer to seal one. The capsules live on /time-capsule (time-capsule.js, app/time_capsule.py). Server text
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
    return typeof path === 'string' && /^\/time-capsule(?:\/[1-9]\d{0,9})?(?:#[a-z]+)?$/.test(path) ? path : '/time-capsule';
  }

  function render(data) {
    const section = $('timeCapsuleHome');
    if (!section) return;
    if (!data || !data.show) {
      section.hidden = true;
      section.dataset.status = '';
      return;
    }
    $('timeCapsuleHomeTitle').textContent = data.title || 'Your time capsule';
    $('timeCapsuleHomeLine').textContent = data.line || '';
    const meter = $('timeCapsuleHomeMeter');
    const progress = Number(data.progress);
    if (meter) {
      meter.hidden = !(data.stage === 'sealed' && Number.isFinite(progress));
      if (!meter.hidden) meter.style.setProperty('--capsule-progress', String(Math.max(0.02, Math.min(1, progress))));
    }
    const actions = $('timeCapsuleHomeActions');
    actions.replaceChildren();
    if (data.action) {
      const go = document.createElement('a');
      go.className = data.stage === 'sealed' ? 'home-card__quiet' : 'home-card__go';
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
    const request = fetch(`${apiBase()}/api/time-capsule/home`, fetchOptions({ headers: { Accept: 'application/json' } }))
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
    const section = $('timeCapsuleHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    $('timeCapsuleHomeActions')?.replaceChildren();
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { safePath, render, state };
  }
  if (typeof document === 'undefined') return;

  // The dashboard's first batch of cards can run before this deferred script, so ask once here too.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => refresh(), { once: true });
  else refresh();

  window.OmniCapsuleHome = { refresh, reset, render };
})();
