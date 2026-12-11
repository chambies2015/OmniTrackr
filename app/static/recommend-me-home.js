// "Recommend me" on the member home: picks waiting from the member's link, or an offer to make the link.
// The link itself lives on the Recommend me tab (dashboard/lazy/postcards.js, app/routers/recommendations.py).
// Server text is only ever set as textContent.
(function () {
  'use strict';

  const REFRESH_GAP_MS = 60 * 1000;
  const SEEN_KEY = 'omnitrackr_recme_seen';
  const HIDE_KEY = 'omnitrackr_recme_offer_hidden';
  const HIDE_DAYS = 30;
  const state = { epoch: 0, request: null, loadedAt: 0, data: null };

  const $ = id => document.getElementById(id);
  const apiBase = () => (typeof API_BASE === 'string' ? API_BASE : '');
  const signedIn = () => (typeof hasStoredAuth === 'function' ? hasStoredAuth() : false);

  function fetchOptions(options = {}) {
    if (typeof authFetchOptions === 'function') return authFetchOptions(options);
    return { credentials: 'same-origin', ...options };
  }

  function read(key) {
    try { return window.localStorage.getItem(key) || ''; } catch (error) { return ''; }
  }
  function write(key, value) {
    try { window.localStorage.setItem(key, value); } catch (error) { /* this visit only */ }
  }

  function offerHidden(now = Date.now()) {
    const until = Number(read(HIDE_KEY));
    return Number.isFinite(until) && until > now;
  }

  function safeLink(path) {
    return typeof path === 'string' && /^\/recommend\/[A-Za-z0-9_-]{16,64}$/.test(path) ? path : null;
  }

  function report(event) {
    try {
      if (typeof navigator.sendBeacon === 'function' && typeof Blob === 'function') {
        navigator.sendBeacon('/api/funnel', new Blob([JSON.stringify({ event })], { type: 'application/json' }));
      }
    } catch (error) { /* analytics only */ }
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  // "Jo picked Arrival for you", "Jo and Sam picked 2 things for you", "5 picks are waiting".
  function headline(data) {
    const picks = Array.isArray(data.picks) ? data.picks : [];
    const waiting = Number(data.waiting) || picks.length;
    if (waiting === 1 && picks[0]) return `${picks[0].from} picked ${picks[0].title} for you`;
    const names = [...new Set(picks.map(pick => pick.from).filter(Boolean))];
    if (waiting <= 3 && names.length === 2) return `${names[0]} and ${names[1]} picked ${waiting} things for you`;
    return `${waiting} picks are waiting for you`;
  }

  function newest(data) {
    const picks = Array.isArray(data.picks) ? data.picks : [];
    return picks.reduce((latest, pick) => (pick && typeof pick.at === 'string' && pick.at > latest ? pick.at : latest), '');
  }

  function covers(picks) {
    const box = $('recmeHomeCovers');
    if (!box) return;
    box.replaceChildren();
    (picks || []).slice(0, 3).forEach(pick => {
      if (pick && typeof pick.image === 'string' && /^https:\/\//.test(pick.image)) {
        const img = el('img', 'recme-home__cover');
        // image_small is a copy sized for this 44 px cover; the stored one goes back in if it fails.
        const small = typeof pick.image_small === 'string' && /^https:\/\//.test(pick.image_small) ? pick.image_small : '';
        img.src = small || pick.image; img.alt = ''; img.loading = 'lazy'; img.decoding = 'async';
        img.referrerPolicy = 'no-referrer'; img.width = 44; img.height = 64;
        img.addEventListener('error', function failed() {
          if (small && img.getAttribute('src') === small) { img.src = pick.image; return; }
          img.removeEventListener('error', failed);
          const blank = el('span', 'recme-home__cover recme-home__cover--blank');
          if (pick.kind) blank.dataset.kind = String(pick.kind);
          img.replaceWith(blank);
        });
        box.appendChild(img);
      } else {
        const blank = el('span', 'recme-home__cover recme-home__cover--blank');
        if (pick && pick.kind) blank.dataset.kind = String(pick.kind);
        box.appendChild(blank);
      }
    });
  }

  function link(label, href, primary) {
    const anchor = el('a', primary ? 'home-card__go' : 'home-card__quiet', label);
    anchor.href = href;
    return anchor;
  }

  function button(label, primary, onClick) {
    const node = el('button', primary ? 'home-card__go' : 'home-card__quiet', label);
    node.type = 'button';
    node.addEventListener('click', onClick);
    return node;
  }

  function say(text) {
    const status = $('recmeHomeStatus');
    if (status) status.textContent = text || '';
  }

  function shareButtons(actions, path) {
    const url = new URL(path, window.location.origin).href;
    actions.appendChild(button('Copy link', true, async () => {
      try { await navigator.clipboard.writeText(url); say('Copied. Send it to anyone you want a pick from.'); }
      catch (error) { say(url); }
      report('recommend_link_shared');
    }));
    if (typeof navigator.share === 'function') {
      actions.appendChild(button('Share', false, () => {
        navigator.share({ title: 'Recommend me something', url }).then(() => report('recommend_link_shared')).catch(() => {});
      }));
    }
  }

  async function makeLink() {
    say('Making your link…');
    try {
      const response = await fetch(`${apiBase()}/recommendations/standing`, fetchOptions({
        method: 'PUT', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: '{}',
      }));
      if (!response.ok) throw new Error('failed');
      const data = await response.json();
      const path = safeLink(data && data.link && data.link.share_path);
      if (!path) throw new Error('failed');
      $('recmeHomeTitle').textContent = 'Your link is ready';
      $('recmeHomeLine').textContent = 'Send it to friends, family or the group chat. Their picks will show up here.';
      const actions = $('recmeHomeActions');
      actions.replaceChildren();
      shareButtons(actions, path);
      actions.appendChild(link('Change the question', '/#recommend-me', false));
      say('');
      $('recmeHome').dataset.status = 'made';
    } catch (error) {
      say('That didn\'t work. Try again from the Recommend me tab.');
    }
  }

  function render(data, now = Date.now()) {
    const section = $('recmeHome');
    if (!section) return;
    state.data = data;
    const actions = $('recmeHomeActions');
    actions?.replaceChildren();
    say('');
    if (data && data.stage === 'waiting' && Number(data.waiting) > 0) {
      $('recmeHomeTitle').textContent = headline(data);
      const picks = Array.isArray(data.picks) ? data.picks : [];
      $('recmeHomeLine').textContent = Number(data.waiting) === 1
        ? 'Add it to your library, put it in Next Up, or pass on it.'
        : `Newest: ${picks.slice(0, 3).map(pick => pick.title).join(', ')}. Add the ones you like and pass on the rest.`;
      covers(picks);
      actions.appendChild(link(Number(data.waiting) === 1 ? 'Take a look' : 'See the picks', '/#recommend-me', true));
      const latest = newest(data);
      section.dataset.status = latest && latest > read(SEEN_KEY) ? 'new' : 'waiting';
      section.dataset.latest = latest;
    } else if (data && data.stage === 'none' && !offerHidden(now)) {
      $('recmeHomeTitle').textContent = 'Let people pick for you';
      $('recmeHomeLine').textContent = 'Make a link and send it round. Friends pick a film, show, game or book for you, '
        + 'no account needed, and you decide what goes in your library.';
      covers([]);
      actions.appendChild(button('Make my link', true, () => { report('recommend_home_make'); makeLink(); }));
      actions.appendChild(button('Not now', false, () => {
        write(HIDE_KEY, String(Date.now() + HIDE_DAYS * 86400000));
        section.hidden = true;
        if (window.OmniHomeLayout && typeof window.OmniHomeLayout.schedule === 'function') window.OmniHomeLayout.schedule();
      }));
      section.dataset.status = 'offer';
    } else {
      section.hidden = true;
      section.dataset.status = '';
      return;
    }
    section.hidden = false;
    if (window.OmniHomeLayout && typeof window.OmniHomeLayout.schedule === 'function') window.OmniHomeLayout.schedule();
  }

  // Opening the inbox counts as having seen what's there, so the card stops asking to be in view.
  function markSeen() {
    const latest = $('recmeHome')?.dataset.latest;
    if (latest && latest > read(SEEN_KEY)) write(SEEN_KEY, latest);
  }

  function refresh(force = false) {
    if (!signedIn()) return Promise.resolve();
    if (!force && state.request && Date.now() - state.loadedAt < REFRESH_GAP_MS) return state.request;
    const epoch = state.epoch;
    state.loadedAt = Date.now();
    const request = fetch(`${apiBase()}/api/recommend-me/home`, fetchOptions({ headers: { Accept: 'application/json' } }))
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
    const section = $('recmeHome');
    if (section) { section.hidden = true; section.dataset.status = ''; }
    $('recmeHomeActions')?.replaceChildren();
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { headline, newest, safeLink, offerHidden, render, state, SEEN_KEY, HIDE_KEY };
  }
  if (typeof document === 'undefined') return;

  document.addEventListener('click', event => {
    const target = event.target && event.target.closest ? event.target.closest('a[href="/#recommend-me"]') : null;
    if (target && $('recmeHome')?.contains(target)) markSeen();
  });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => refresh(), { once: true });
  else refresh();

  window.OmniRecommendMeHome = { refresh, reset, render, markSeen };
})();
