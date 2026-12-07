// "The weekly question" on the member home: this week's question until the member answers, then friends'
// answers that came in since they last looked. The page itself is /weekly-question (weekly-question.js,
// app/weekly_question.py). Server text is only set as textContent.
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
    return typeof path === 'string' && /^\/weekly-question(?:#[a-z]+)?$/.test(path) ? path : '/weekly-question';
  }

  function render(data) {
    const section = $('weeklyQuestionHome');
    if (!section) return;
    if (!data || !data.show) {
      section.hidden = true;
      section.dataset.status = '';
      return;
    }
    const number = Number(data.number) > 0 ? ` · No. ${Number(data.number)}` : '';
    $('weeklyQuestionHomeEyebrow').textContent = data.status === 'new'
      ? `This week's question${number}` : `The weekly question${number}`;
    $('weeklyQuestionHomeTitle').textContent = String(data.question || "This week's question");
    $('weeklyQuestionHomeLine').textContent = String(data.line || '');
    const actions = $('weeklyQuestionHomeActions');
    actions.replaceChildren();
    if (data.action) {
      const go = document.createElement('a');
      go.className = data.status === 'done' ? 'home-card__quiet' : 'home-card__go';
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
    const request = fetch(`${apiBase()}/api/weekly-question/home`, fetchOptions({ headers: { Accept: 'application/json' } }))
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
    const section = $('weeklyQuestionHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    $('weeklyQuestionHomeActions')?.replaceChildren();
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { safePath, render, state };
  }
  if (typeof document === 'undefined') return;

  // The dashboard's first batch of cards can run before this deferred script, so ask once here too.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => refresh(), { once: true });
  else refresh();

  window.OmniWeeklyQuestionHome = { refresh, reset, render };
})();
