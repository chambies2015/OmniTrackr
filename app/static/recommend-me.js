// Recommend me something (/recommend/<token>): pick a format, find the title, add a line, send.
// The page is drawn on the server (app/routers/recommend_me.py); this script runs the title search,
// sends the pick to /recommendations/public/<token> and shows the thank-you.
(function () {
  'use strict';

  const SEARCH_DELAY = 220;

  function report(event) {
    report.sent = report.sent || new Set();
    if (report.sent.has(event)) return;
    report.sent.add(event);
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

  function cover(item, kind) {
    const src = item && (item.thumb || item.image);
    if (src && /^https:\/\//.test(src)) {
      const img = el('img', 'rm-cover');
      img.src = src;
      img.alt = '';
      img.loading = 'lazy';
      img.decoding = 'async';
      img.referrerPolicy = 'no-referrer';
      img.width = 38;
      img.height = 54;
      return img;
    }
    const blank = el('span', 'rm-cover');
    blank.setAttribute('aria-hidden', 'true');
    if (kind) blank.dataset.kind = kind;
    return blank;
  }

  function metaLine(item) {
    return [item.label, item.year, item.creator].filter(Boolean).join(' · ');
  }

  function setup(root) {
    const token = root.dataset.token;
    const form = document.getElementById('rmForm');
    if (!form || !token) return;
    const input = document.getElementById('rmTitle');
    const list = document.getElementById('rmResults');
    const picked = document.getElementById('rmPicked');
    const hint = document.getElementById('rmTitleHint');
    const status = document.getElementById('rmStatus');
    const send = document.getElementById('rmSend');
    const thanks = document.getElementById('rmThanks');
    let choice = null;
    let results = [];
    let active = -1;
    let timer = null;
    let asked = 0;

    const kind = () => form.querySelector('input[name="category"]:checked')?.dataset.kind || '';
    const category = () => form.querySelector('input[name="category"]:checked')?.value || '';

    function say(text, bad) {
      status.textContent = text || '';
      status.classList.toggle('rm-status--bad', Boolean(bad));
    }

    function closeList() {
      list.hidden = true;
      list.replaceChildren();
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
      active = -1;
    }

    function highlight(index) {
      const options = [...list.querySelectorAll('[role="option"]')];
      options.forEach((option, at) => option.setAttribute('aria-selected', at === index ? 'true' : 'false'));
      active = index;
      if (options[index]) {
        input.setAttribute('aria-activedescendant', options[index].id);
        options[index].scrollIntoView({ block: 'nearest' });
      }
    }

    function showPicked() {
      picked.replaceChildren();
      if (!choice) { picked.hidden = true; hint.hidden = false; return; }
      const text = el('div', 'rm-result__text');
      text.append(el('strong', 'rm-result__title', choice.title), el('span', 'rm-result__meta', metaLine(choice)));
      const clear = el('button', 'rm-picked__clear', 'Change');
      clear.type = 'button';
      clear.addEventListener('click', () => { choice = null; showPicked(); input.focus(); input.select(); });
      picked.append(cover(choice, choice.kind), text, clear);
      picked.hidden = false;
      hint.hidden = true;
    }

    async function fillCover(item) {
      if (item.image) return;
      try {
        const query = new URLSearchParams({ kind: item.kind, title: item.title });
        if (item.year) query.set('year', String(item.year));
        if (item.creator) query.set('creator', item.creator);
        const response = await fetch(`/api/top-nine/art?${query}`, { credentials: 'omit' });
        if (!response.ok) return;
        const data = await response.json();
        if (choice === item && data.image) {
          item.image = data.image;
          item.thumb = data.thumb || data.image;
          showPicked();
        }
      } catch (error) { /* a typed title still sends */ }
    }

    function choose(item) {
      choice = { ...item };
      input.value = item.title;
      closeList();
      showPicked();
      fillCover(choice);
    }

    function render(items, text) {
      list.replaceChildren();
      results = items;
      if (!items.length) {
        const note = el('li', 'rm-results__note', `Nothing on OmniTrackr yet for “${text}”. Keep typing the full title and send it anyway.`);
        note.setAttribute('role', 'presentation');
        list.append(note);
      }
      items.forEach((item, index) => {
        const option = el('li');
        option.id = `rmOption${index}`;
        option.setAttribute('role', 'option');
        option.setAttribute('aria-selected', 'false');
        const body = el('span', 'rm-result__text');
        body.append(el('span', 'rm-result__title', item.title), el('span', 'rm-result__meta', metaLine(item)));
        option.append(cover(item, item.kind), body);
        option.addEventListener('mousedown', event => event.preventDefault());
        option.addEventListener('click', () => choose(item));
        list.append(option);
      });
      list.hidden = false;
      input.setAttribute('aria-expanded', items.length ? 'true' : 'false');
      active = -1;
    }

    async function search() {
      const text = input.value.trim();
      if (text.length < 2) { closeList(); return; }
      const ticket = ++asked;
      try {
        const query = new URLSearchParams({ q: text, kind: kind() });
        const response = await fetch(`/api/top-nine/search?${query}`, { credentials: 'omit' });
        if (!response.ok || ticket !== asked) return;
        const data = await response.json();
        if (ticket !== asked || document.activeElement !== input) return;
        render((data.results || []).slice(0, 8), text);
      } catch (error) { closeList(); }
    }

    input.addEventListener('input', () => {
      if (choice && input.value.trim() !== choice.title) { choice = null; showPicked(); }
      clearTimeout(timer);
      timer = setTimeout(search, SEARCH_DELAY);
    });
    input.addEventListener('keydown', event => {
      if (list.hidden || !results.length) return;
      if (event.key === 'ArrowDown') { event.preventDefault(); highlight(Math.min(results.length - 1, active + 1)); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); highlight(Math.max(0, active - 1)); }
      else if (event.key === 'Enter' && active >= 0) { event.preventDefault(); choose(results[active]); }
      else if (event.key === 'Escape') { closeList(); }
    });
    input.addEventListener('blur', () => setTimeout(closeList, 120));
    form.querySelectorAll('input[name="category"]').forEach(radio => radio.addEventListener('change', () => {
      if (choice && choice.kind !== kind()) { choice = null; showPicked(); }
      if (input.value.trim().length >= 2) search();
    }));

    form.addEventListener('submit', async event => {
      event.preventDefault();
      const title = input.value.trim();
      const name = form.elements.guest_name.value.trim();
      if (!title) { say('Type a title first.', true); input.focus(); return; }
      if (!name) { say('Add your name so they know who it\'s from.', true); form.elements.guest_name.focus(); return; }
      const usePick = choice && choice.title === title && choice.kind === kind();
      const payload = {
        guest_name: name,
        category: category(),
        title,
        reason: form.elements.reason.value.trim(),
        website: form.elements.website.value,
      };
      if (usePick) {
        if (choice.year) payload.year = choice.year;
        if (choice.creator) payload.creator = choice.creator;
        if (choice.image) payload.image = choice.image;
      }
      send.disabled = true;
      say('Sending…');
      try {
        // Same-origin, so a member sending a pick hears later if it was taken.
        const response = await fetch(`/recommendations/public/${encodeURIComponent(token)}`, {
          method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          const detail = typeof data.detail === 'string' ? data.detail : 'Check the title and your name, then try again.';
          throw new Error(response.status === 409 && /already/.test(detail) ? 'Someone already sent that one. Got another?' : detail);
        }
        const sent = usePick ? choice : { title, kind: kind(), label: form.querySelector('input[name="category"]:checked + span')?.textContent };
        const pick = document.getElementById('rmThanksPick');
        const text = el('div');
        text.append(el('strong', '', sent.title), el('span', 'rm-result__meta', metaLine(sent)));
        pick.replaceChildren(cover(sent, sent.kind), text);
        const another = document.getElementById('rmAnother');
        if (another) another.hidden = data.state && data.state !== 'open';
        form.hidden = true;
        thanks.hidden = false;
        thanks.focus();
        say('');
      } catch (error) {
        say(error.message || 'That didn\'t go through. Try again in a moment.', true);
      } finally {
        send.disabled = false;
      }
    });

    document.getElementById('rmAnother')?.addEventListener('click', () => {
      const keepName = form.elements.guest_name.value;
      form.reset();
      form.elements.guest_name.value = keepName;
      choice = null;
      showPicked();
      thanks.hidden = true;
      form.hidden = false;
      input.focus();
    });
  }

  function setupOwner(root) {
    root.querySelectorAll('[data-rm-copy]').forEach(button => {
      const link = new URL(button.dataset.rmCopy, location.origin).href;
      const note = root.querySelector('[data-rm-copied]');
      button.addEventListener('click', async () => {
        try { await navigator.clipboard.writeText(link); if (note) note.textContent = 'Copied.'; }
        catch (error) { if (note) note.textContent = link; }
        report('recommend_link_shared');
      });
    });
    root.querySelectorAll('[data-rm-share]').forEach(button => {
      if (typeof navigator.share !== 'function') return;
      button.hidden = false;
      button.addEventListener('click', () => {
        navigator.share({ title: 'Recommend me something', url: new URL(button.dataset.rmShare, location.origin).href })
          .then(() => report('recommend_link_shared')).catch(() => {});
      });
    });
  }

  function start() {
    const root = document.getElementById('rmPage');
    if (!root) return;
    setup(root);
    setupOwner(root);
    root.querySelectorAll('[data-rm-signup]').forEach(link => link.addEventListener('click', () => report('recommend_signup_clicked')));
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { metaLine };
  if (typeof document === 'undefined') return;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
