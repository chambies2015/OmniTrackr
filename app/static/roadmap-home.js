// "Roadmap vote" on the member home: the month's vote while the member has backings left, or the idea they backed
// winning or shipping. Voting happens on /roadmap (app/routers/roadmap.py). Server text is only set as textContent.
(function () {
  'use strict';

  const REFRESH_GAP_MS = 60 * 1000;
  const state = { epoch: 0, request: null, loadedAt: 0 };

  const $ = id => (typeof document !== 'undefined' ? document.getElementById(id) : null);
  const apiBase = () => (typeof API_BASE === 'string' ? API_BASE : '');
  const signedIn = () => (typeof hasStoredAuth === 'function' ? hasStoredAuth() : false);

  function fetchOptions(options = {}) {
    if (typeof authFetchOptions === 'function') return authFetchOptions(options);
    return { credentials: 'same-origin', ...options };
  }

  // Same-site paths only: the roadmap itself, or where a shipped idea lives.
  function safePath(path) {
    return typeof path === 'string' && /^\/[A-Za-z0-9\-._~/?=&#%]{0,199}$/.test(path) && !path.startsWith('//') ? path : '/roadmap#vote';
  }

  function render(data) {
    const section = $('roadmapHome');
    if (!section) return;
    if (!data || !data.show) {
      section.hidden = true;
      section.dataset.status = '';
      return;
    }
    $('roadmapHomeEyebrow').textContent = data.status === 'won' ? 'Roadmap' : String(data.eyebrow || 'Roadmap vote');
    $('roadmapHomeTitle').textContent = String(data.title || 'What should OmniTrackr build next?');
    $('roadmapHomeLine').textContent = String(data.line || '');
    const actions = $('roadmapHomeActions');
    actions.replaceChildren();
    if (data.action) {
      const go = document.createElement('a');
      go.className = 'home-card__go';
      go.textContent = String(data.action.label || 'Open');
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
    const request = fetch(`${apiBase()}/api/roadmap/home`, fetchOptions({ headers: { Accept: 'application/json' } }))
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
    const section = $('roadmapHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    $('roadmapHomeActions')?.replaceChildren();
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { safePath, render, state };
  }
  if (typeof document === 'undefined') return;

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => refresh(), { once: true });
  else refresh();

  window.OmniRoadmapHome = { refresh, reset, render };
})();
