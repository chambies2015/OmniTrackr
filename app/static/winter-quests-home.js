// "Winter quests" on the member home, from the week before Christmas to early March: this week's three quests
// with ticks and stamps, the season's total, and a link to the trail. Before the first Monday it offers the
// Monday reminder instead. Everything is decided and counted on the server (app/winter_quests.py); server
// text is only set as textContent.
(function () {
  'use strict';

  const REFRESH_GAP_MS = 20 * 1000;
  const state = { epoch: 0, request: null, loadedAt: 0, card: null, shown: false };

  const $ = id => document.getElementById(id);
  const apiBase = () => (typeof API_BASE === 'string' ? API_BASE : '');
  const signedIn = () => (typeof hasStoredAuth === 'function' ? hasStoredAuth() : false);
  const tz = () => -new Date().getTimezoneOffset();

  function fetchOptions(options = {}) {
    if (typeof authFetchOptions === 'function') return authFetchOptions(options);
    return { credentials: 'same-origin', ...options };
  }

  async function send(path, body) {
    const response = await fetch(`${apiBase()}${path}`, fetchOptions({
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    }));
    let data = {};
    try { data = await response.json(); } catch (error) { data = {}; }
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'That didn’t work. Please try again.');
    return data;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function plural(n, one, many) { return `${n} ${n === 1 ? one : many}`; }

  function setStatus(text) {
    const node = $('winterQuestsHomeStatus');
    if (node) node.textContent = text || '';
  }

  function link(label, className) {
    const go = el('a', className || 'home-card__go', label);
    go.href = '/winter-quests';
    return go;
  }

  function questRow(quest) {
    const item = el('li', `wq-home__quest wq-home__quest--t${quest.tier}${quest.done ? ' is-done' : ''}${quest.new ? ' is-new' : ''}`);
    const tick = el('span', 'wq-home__tick', quest.done ? '✓' : '');
    tick.setAttribute('aria-hidden', 'true');
    item.appendChild(tick);
    const label = el('span', 'wq-home__label', quest.label);
    item.appendChild(label);
    const extra = quest.done ? 'done' : (quest.target > 1 ? `${quest.count} of ${quest.target}` : '');
    if (extra) item.appendChild(el('span', 'wq-home__count', extra));
    const stamps = el('span', 'wq-home__stamps', '');
    stamps.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < quest.stamps; i += 1) stamps.appendChild(el('span', 'wq-home__stamp'));
    item.appendChild(stamps);
    item.appendChild(el('span', 'wq-sr', plural(quest.stamps, 'stamp', 'stamps')));
    return item;
  }

  function reminderButtons(data, actions) {
    const remind = data.remind || {};
    if (!remind.email) {
      const email = el('button', 'home-card__quiet', 'Email me on Mondays');
      email.type = 'button';
      email.addEventListener('click', () => turnOn(email, { email: true }, 'Done. The quests arrive by email on Monday mornings.'));
      actions.appendChild(email);
    }
    const push = window.omniPush;
    if (!remind.push && push && typeof push.turnOn === 'function') {
      const button = el('button', 'home-card__quiet', 'Notify this device');
      button.type = 'button';
      button.addEventListener('click', () => turnOnPush(button));
      actions.appendChild(button);
    }
  }

  function render(data) {
    const section = $('winterQuestsHome');
    if (!section) return;
    state.card = data;
    if (!data || !data.show) {
      section.hidden = true;
      section.dataset.status = '';
      return;
    }
    const list = $('winterQuestsHomeList');
    const actions = $('winterQuestsHomeActions');
    list.replaceChildren();
    actions.replaceChildren();
    $('winterQuestsHomeStamps').textContent = String(data.stamps || 0);
    if (data.phase === 'soon') {
      $('winterQuestsHomeEyebrow').textContent = `Starts ${data.starts}`;
      $('winterQuestsHomeTitle').textContent = 'Winter quests';
      $('winterQuestsHomeLine').textContent = data.line || '';
      actions.appendChild(link('How it works'));
      reminderButtons(data, actions);
    } else if (data.phase === 'over') {
      $('winterQuestsHomeEyebrow').textContent = 'Winter quests';
      $('winterQuestsHomeTitle').textContent = 'The trail is done for this winter';
      $('winterQuestsHomeLine').textContent = data.line || '';
      actions.appendChild(link('See my trail', 'home-card__quiet'));
    } else {
      const week = data.week || {};
      $('winterQuestsHomeEyebrow').textContent = `Winter quests · week ${week.number} of ${data.weeks}`;
      $('winterQuestsHomeTitle').textContent = week.name || 'This week’s quests';
      $('winterQuestsHomeLine').textContent = data.line || '';
      (data.quests || []).forEach(quest => list.appendChild(questRow(quest)));
      actions.appendChild(link(data.can_swap ? 'See the trail or swap one' : 'See the trail'));
      if (!(data.remind || {}).email && !(data.remind || {}).push) reminderButtons(data, actions);
    }
    list.hidden = !list.children.length;
    section.dataset.status = data.phase === 'on' ? (data.status === 'swept' ? 'swept' : (data.status === 'new' ? 'new' : 'on')) : data.phase;
    section.hidden = false;
    if ((data.quests || []).some(quest => quest.new)) {
      send('/api/winter-quests/seen', { tz: tz() }).catch(() => {});
    }
    if (window.OmniHomeLayout && typeof window.OmniHomeLayout.schedule === 'function') window.OmniHomeLayout.schedule();
  }

  async function turnOn(button, change, message) {
    button.disabled = true;
    try {
      const data = await send('/api/winter-quests/remind', { ...change, tz: tz() });
      render({ ...data, show: true });
      setStatus(message);
    } catch (error) {
      button.disabled = false;
      setStatus(error.message);
    }
  }

  async function turnOnPush(button) {
    button.disabled = true;
    let result = 'off';
    try {
      result = window.omniPush.state() === 'on' ? 'on' : await window.omniPush.turnOn('winter_quests');
    } catch (error) {
      result = 'off';
    }
    if (result !== 'on') {
      button.disabled = false;
      setStatus(result === 'blocked' ? 'Notifications are blocked for OmniTrackr in this browser’s settings.' : 'Notifications didn’t turn on. Please try again.');
      return;
    }
    await turnOn(button, { push: true }, 'Done. This device hears about new quests on Monday mornings.');
  }

  function refresh(force = false) {
    if (!signedIn()) return Promise.resolve();
    if (!force && state.request && Date.now() - state.loadedAt < REFRESH_GAP_MS) return state.request;
    const epoch = state.epoch;
    state.loadedAt = Date.now();
    // Opened from a link to the card (/#winter-quests): bring a hidden card back once.
    const show = window.location.hash === '#winter-quests' && !state.shown;
    if (show) state.shown = true;
    const request = (show
      ? send('/api/winter-quests/show', { tz: tz() })
      : fetch(`${apiBase()}/api/winter-quests?tz=${tz()}`, fetchOptions({ headers: { Accept: 'application/json' } }))
        .then(response => (response.ok ? response.json() : null)))
      .then(data => { if (data && epoch === state.epoch && signedIn()) render(data); })
      .catch(() => { /* Optional card; the dashboard works without it. */ });
    state.request = request;
    return request;
  }

  function reset() {
    state.epoch += 1;
    state.request = null;
    state.loadedAt = 0;
    state.card = null;
    const section = $('winterQuestsHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    ['winterQuestsHomeList', 'winterQuestsHomeActions'].forEach(id => $(id)?.replaceChildren());
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { plural, state };
  if (typeof document === 'undefined') return;

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => refresh(), { once: true });
  else refresh();
  // Coming back to the tab after logging something elsewhere shows the ticks without a reload.
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') refresh(); });

  window.OmniWinterQuestsHome = { refresh, reset, render };
})();
