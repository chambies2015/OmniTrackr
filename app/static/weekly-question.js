// The weekly question (/weekly-question). The page is drawn on the server; this script runs the title picker,
// saves or takes back an answer, and the "Good one" likes. Nothing from the server is ever set as HTML.
(function () {
  'use strict';

  const FORMATS = new Set(['movies', 'tv-shows', 'anime', 'video-games', 'music', 'books', 'manga', 'podcasts', 'audiobooks']);

  function safeImage(url) {
    return typeof url === 'string' && /^https:\/\/[^\s"'<>]+$/.test(url) && url.length <= 1000 ? url : null;
  }

  function safeFormat(value) {
    return FORMATS.has(value) ? value : '';
  }

  if (typeof module === 'object' && module.exports) {
    module.exports = { safeImage, safeFormat };
    return;
  }

  const HOME = '/weekly-question';

  async function api(path, options = {}) {
    const init = { method: options.method || 'GET', credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (options.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, init);
    if (response.status === 401) {
      window.location.href = `/?next=${encodeURIComponent(HOME)}#login`;
      throw new Error('Please log in again.');
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = Array.isArray(data.detail) ? data.detail[0] && data.detail[0].msg : data.detail;
      if (response.status === 429 && !detail) throw new Error('Slow down a little and try again in a minute.');
      throw new Error(String(detail || 'Something went wrong. Please try again.').replace(/^Value error, /, ''));
    }
    return data;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function say(node, text, tone) {
    if (!node) return;
    node.textContent = text || '';
    if (tone) node.dataset.tone = tone; else delete node.dataset.tone;
  }

  function coverOf(entry) {
    const box = el('span', 'wq-cover wq-cover--small');
    box.dataset.format = safeFormat(entry.category);
    const src = safeImage(entry.image);
    if (src) {
      const img = el('img');
      img.src = src;
      img.alt = '';
      img.loading = 'lazy';
      img.decoding = 'async';
      img.referrerPolicy = 'no-referrer';
      box.appendChild(img);
    } else {
      box.classList.add('wq-cover--letter');
      box.textContent = String(entry.title || '?').slice(0, 1).toUpperCase();
      box.setAttribute('aria-hidden', 'true');
    }
    return box;
  }

  function meta(entry) {
    return [entry.format, entry.year, entry.creator].filter(Boolean).map(String).join(' · ');
  }

  // ---------------------------------------------------------------- picker

  function startPicker() {
    const form = document.querySelector('[data-wq-form]');
    if (!form) return;
    const block = document.getElementById('wqChoices');
    let start = { choices: [], current: null };
    try { start = JSON.parse(block ? block.textContent : '{}') || start; } catch (error) { /* empty picker */ }
    const list = form.querySelector('[data-wq-choices]');
    const search = form.querySelector('[data-wq-search]');
    const chosenBox = form.querySelector('[data-wq-chosen]');
    const submit = form.querySelector('[data-wq-submit]');
    const status = form.querySelector('[data-wq-status]');
    let chosen = start.current && start.current.category ? start.current : null;
    let timer = 0;
    let asked = 0;

    function showChosen() {
      chosenBox.replaceChildren();
      if (!chosen) {
        chosenBox.hidden = true;
        submit.disabled = true;
        return;
      }
      chosenBox.hidden = false;
      const label = el('p', 'wq-chosen__label', 'Your pick');
      const title = el('p', 'wq-chosen__title', chosen.title);
      const again = el('button', 'wq-link-button', 'Pick a different one');
      again.type = 'button';
      again.addEventListener('click', () => { chosen = null; showChosen(); search.focus(); });
      chosenBox.append(label, title, again);
      submit.disabled = false;
    }

    function draw(results, emptyText) {
      list.replaceChildren();
      if (!results.length) {
        list.appendChild(el('li', 'wq-choices__empty', emptyText));
        return;
      }
      results.forEach(entry => {
        const item = el('li');
        const button = el('button', 'wq-choice');
        button.type = 'button';
        button.setAttribute('aria-pressed', chosen && chosen.category === entry.category && chosen.item_id === entry.id ? 'true' : 'false');
        const text = el('span', 'wq-choice__text');
        text.append(el('span', 'wq-choice__title', entry.title), el('span', 'wq-choice__meta', meta(entry)));
        button.append(coverOf(entry), text);
        button.addEventListener('click', () => {
          chosen = { category: entry.category, item_id: entry.id, title: entry.title };
          list.querySelectorAll('.wq-choice').forEach(node => node.setAttribute('aria-pressed', 'false'));
          button.setAttribute('aria-pressed', 'true');
          showChosen();
        });
        item.appendChild(button);
        list.appendChild(item);
      });
    }

    draw(Array.isArray(start.choices) ? start.choices : [],
      'Your library is empty. Add a few titles you love, then come back to answer.');
    showChosen();

    search.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const text = search.value.trim();
        const ticket = ++asked;
        try {
          const data = await api(`/api/weekly-question/library?q=${encodeURIComponent(text)}`);
          if (ticket !== asked) return;
          draw(Array.isArray(data.results) ? data.results : [],
            text ? `Nothing called "${text}" in your library yet.` : 'Your library is empty.');
        } catch (error) {
          if (ticket === asked) say(status, error.message, 'error');
        }
      }, 220);
    });

    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (!chosen) {
        say(status, 'Pick a title from your library first.', 'error');
        return;
      }
      const who = form.querySelector('input[name="visibility"]:checked');
      submit.disabled = true;
      say(status, 'Saving…');
      try {
        await api('/api/weekly-question', {
          method: 'POST',
          body: { category: chosen.category, item_id: chosen.item_id, note: form.querySelector('[data-wq-note]').value,
            visibility: who ? who.value : 'friends',
            week: typeof start.week === 'string' ? start.week : undefined },
        });
        window.location.reload();
      } catch (error) {
        submit.disabled = false;
        say(status, error.message, 'error');
      }
    });

    const cancel = form.querySelector('[data-wq-cancel]');
    if (cancel) {
      cancel.addEventListener('click', () => {
        document.getElementById('wqPick').hidden = true;
        const edit = document.querySelector('[data-wq-edit]');
        if (edit) { edit.hidden = false; edit.focus(); }
      });
    }
  }

  // ---------------------------------------------------------------- my answer

  function startMine() {
    const edit = document.querySelector('[data-wq-edit]');
    if (edit) {
      edit.addEventListener('click', () => {
        const pick = document.getElementById('wqPick');
        if (!pick) return;
        pick.hidden = false;
        edit.hidden = true;
        pick.querySelector('[data-wq-search]')?.focus();
      });
    }
    const remove = document.querySelector('[data-wq-remove]');
    if (remove) {
      remove.addEventListener('click', async () => {
        const status = document.querySelector('[data-wq-mine-status]');
        if (!remove.classList.contains('wq-armed')) {
          remove.classList.add('wq-armed');
          remove.textContent = 'Press again to take it back';
          say(status, 'Your likes on it go too.');
          return;
        }
        remove.disabled = true;
        try {
          await api('/api/weekly-question', { method: 'DELETE' });
          window.location.reload();
        } catch (error) {
          remove.disabled = false;
          say(status, error.message, 'error');
        }
      });
    }
  }

  // ---------------------------------------------------------------- likes

  function startLikes() {
    document.addEventListener('click', async event => {
      const button = event.target.closest && event.target.closest('[data-wq-like]');
      if (!button || button.disabled) return;
      const id = Number(button.dataset.wqLike);
      if (!Number.isInteger(id) || id < 1) return;
      const on = button.getAttribute('aria-pressed') !== 'true';
      button.disabled = true;
      try {
        const data = await api(`/api/weekly-question/answers/${id}/like`, { method: on ? 'PUT' : 'DELETE' });
        button.setAttribute('aria-pressed', data.liked ? 'true' : 'false');
        button.querySelector('[data-wq-like-label]').textContent = data.liked ? 'Liked' : 'Good one';
        const count = Number(data.nods) || 0;
        button.querySelector('[data-wq-like-count]').textContent = count ? String(count) : '';
      } catch (error) {
        button.title = error.message;
      } finally {
        button.disabled = false;
      }
    });
  }

  function start() {
    startPicker();
    startMine();
    startLikes();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
})();
