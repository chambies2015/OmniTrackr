// Shelf reset (/shelf-reset). The page is drawn on the server; this runs the card deck (one loose end at a time,
// four answers, undo, keys 1-4), the Start and Done buttons, and the summary's "Finished it" and "Bring back".
// Nothing from the server is ever set as HTML.
(function () {
  'use strict';

  const FORMATS = new Set(['movies', 'tv-shows', 'anime', 'video-games', 'music', 'books', 'manga', 'podcasts', 'audiobooks']);
  const ANSWERS = ['pick', 'keep', 'finished', 'let_go'];
  const SAID = { pick: 'Picked', keep: 'Kept', finished: 'Ticked off', let_go: 'Let go' };

  function safeImage(url) {
    return typeof url === 'string' && /^https:\/\/[^\s"'<>]+$/.test(url) && url.length <= 1000 ? url : null;
  }

  function safeFormat(value) {
    return FORMATS.has(value) ? value : '';
  }

  if (typeof module === 'object' && module.exports) {
    module.exports = { safeImage, safeFormat, ANSWERS };
    return;
  }

  const HOME = '/shelf-reset';

  async function api(path, body) {
    const init = { method: 'POST', credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body);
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
      throw new Error(String(detail || 'Something went wrong. Please try again.'));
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

  async function loadDeck() {
    const response = await fetch('/api/shelf-reset/deck', { credentials: 'same-origin', headers: { Accept: 'application/json' } });
    if (response.status === 401) {
      window.location.href = `/?next=${encodeURIComponent(HOME)}#login`;
      return null;
    }
    if (!response.ok) throw new Error('Your cards didn\'t load. Reload the page to try again.');
    return response.json();
  }

  // ---------------------------------------------------------------- the deck

  function deck(root, data) {
    const stage = root.querySelector('[data-sr-stage]');
    const count = root.querySelector('[data-sr-count]');
    const meter = root.querySelector('[data-sr-meter]');
    const picksLine = root.querySelector('[data-sr-picks]');
    const status = root.querySelector('[data-sr-status]');
    const undo = root.querySelector('[data-sr-undo]');
    const done = root.querySelector('[data-sr-done]');
    const buttons = Array.from(root.querySelectorAll('[data-sr-answer]'));
    const cards = Array.isArray(data.cards) ? data.cards.slice() : [];
    const history = [];
    let progress = data.progress || { total: cards.length, sorted: 0, counts: {}, max_picks: 5 };
    let busy = false;

    function picks() { return Number((progress.counts || {}).pick) || 0; }

    function drawTop() {
      const total = Math.max(Number(progress.total) || 0, Number(progress.sorted) || 0);
      const sorted = Number(progress.sorted) || 0;
      count.textContent = cards.length ? `${sorted} of ${total} sorted` : `All ${sorted} sorted`;
      meter.style.width = total ? `${Math.min(100, Math.round((sorted / total) * 100))}%` : '100%';
      const max = Number(progress.max_picks) || 5;
      picksLine.textContent = `Picks: ${picks()} of ${max}`;
      const full = picks() >= max;
      const pickButton = buttons.find(button => button.dataset.srAnswer === 'pick');
      if (pickButton) {
        pickButton.disabled = full || !cards.length;
        pickButton.title = full ? 'You have all your picks. Take one back with Undo to swap.' : '';
      }
      buttons.forEach(button => { if (button.dataset.srAnswer !== 'pick') button.disabled = !cards.length; });
      undo.hidden = !history.length;
    }

    function cover(card) {
      const box = el('div', 'sr-big-cover');
      box.dataset.format = safeFormat(card.category);
      const src = safeImage(card.image);
      if (src) {
        const img = el('img');
        img.src = src; img.alt = ''; img.decoding = 'async'; img.referrerPolicy = 'no-referrer';
        img.addEventListener('error', () => { img.remove(); box.textContent = String(card.title || '?').slice(0, 1).toUpperCase(); });
        box.appendChild(img);
      } else {
        box.textContent = String(card.title || '?').slice(0, 1).toUpperCase();
      }
      return box;
    }

    function drawCard() {
      stage.replaceChildren();
      const card = cards[0];
      if (!card) {
        const end = el('div', 'sr-end');
        end.appendChild(el('p', 'sr-end__mark', '✓'));
        end.appendChild(el('h2', '', "That's the lot"));
        end.appendChild(el('p', 'sr-hint', 'Press Done to see your picks and what you let go of.'));
        const finish = el('button', 'button', 'Done, show my summary');
        finish.type = 'button';
        finish.addEventListener('click', finishReset);
        end.appendChild(finish);
        stage.appendChild(end);
        drawTop();
        finish.focus();
        return;
      }
      const article = el('article', 'sr-flip');
      article.dataset.format = safeFormat(card.category);
      article.appendChild(cover(card));
      const body = el('div', 'sr-flip__body');
      const tag = el('p', 'sr-flip__tag');
      tag.appendChild(el('span', 'sr-pill', card.format || ''));
      tag.appendChild(el('span', `sr-pill sr-pill--${card.kind === 'stalled' ? 'stalled' : 'waiting'}`,
        card.kind === 'stalled' ? 'Stopped' : 'Never started'));
      body.appendChild(tag);
      const title = el('h2', 'sr-flip__title', card.title);
      title.id = 'srCardTitle';
      body.appendChild(title);
      const meta = [card.year, card.creator].filter(Boolean).join(' · ');
      if (meta) body.appendChild(el('p', 'sr-flip__meta', meta));
      body.appendChild(el('p', 'sr-flip__line', card.line || ''));
      article.appendChild(body);
      stage.appendChild(article);
      requestAnimationFrame(() => article.classList.add('is-in'));
      drawTop();
    }

    async function choose(answer) {
      const card = cards[0];
      if (!card || busy || !ANSWERS.includes(answer)) return;
      if (answer === 'pick' && picks() >= (Number(progress.max_picks) || 5)) return;
      busy = true;
      buttons.forEach(button => { button.dataset.busy = 'true'; });
      say(status, '');
      const leaving = stage.querySelector('.sr-flip');
      if (leaving) leaving.dataset.leave = answer;
      try {
        progress = await api('/api/shelf-reset/answer', { category: card.category, item_id: card.id, answer });
        history.push({ card: cards.shift(), answer });
        say(status, `${SAID[answer]}: ${card.title}`);
        drawCard();
      } catch (error) {
        if (leaving) delete leaving.dataset.leave;
        say(status, error.message, 'error');
      } finally {
        busy = false;
        buttons.forEach(button => { delete button.dataset.busy; });
      }
    }

    async function takeBack() {
      const last = history[history.length - 1];
      if (!last || busy) return;
      busy = true;
      try {
        progress = await api('/api/shelf-reset/take-back', { category: last.card.category, item_id: last.card.id });
        history.pop();
        cards.unshift(last.card);
        say(status, last.answer === 'finished'
          ? `Back in the pile: ${last.card.title}. It's still ticked off in your library.`
          : `Back in the pile: ${last.card.title}`);
        drawCard();
      } catch (error) {
        say(status, error.message, 'error');
      } finally {
        busy = false;
      }
    }

    async function finishReset() {
      if (busy) return;
      busy = true;
      say(status, 'Adding it up…');
      try {
        await api('/api/shelf-reset/done');
        window.location.reload();
      } catch (error) {
        busy = false;
        say(status, error.message, 'error');
      }
    }

    buttons.forEach(button => button.addEventListener('click', () => choose(button.dataset.srAnswer)));
    undo.addEventListener('click', takeBack);
    done.addEventListener('click', finishReset);
    document.addEventListener('keydown', event => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target;
      if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
      const index = ['1', '2', '3', '4'].indexOf(event.key);
      if (index >= 0) { event.preventDefault(); choose(ANSWERS[index]); }
      else if (event.key === 'u' || event.key === 'U') { event.preventDefault(); takeBack(); }
    });
    drawCard();
  }

  // ---------------------------------------------------------------- start + summary

  function wireStart() {
    document.querySelectorAll('[data-sr-start]').forEach(button => {
      button.addEventListener('click', async () => {
        const status = button.closest('section')?.querySelector('[data-sr-status]');
        button.disabled = true;
        say(status, 'Finding your loose ends…');
        try {
          await api('/api/shelf-reset/start');
          window.location.reload();
        } catch (error) {
          button.disabled = false;
          say(status, error.message, 'error');
        }
      });
    });
  }

  function wireSummary() {
    document.querySelectorAll('[data-sr-tick]').forEach(button => {
      button.addEventListener('click', async () => {
        const status = button.closest('section')?.querySelector('[data-sr-status]');
        button.disabled = true;
        try {
          const data = await api('/api/shelf-reset/finished-pick', { category: button.dataset.category, item_id: Number(button.dataset.id) });
          const row = button.closest('.sr-pick');
          row?.classList.add('sr-pick--done');
          const tick = el('span', 'sr-tick', 'Finished');
          tick.dataset.done = 'true';
          button.replaceWith(tick);
          const head = document.getElementById('srPicksTitle');
          if (head) head.textContent = `${Number(data.done) || 0} of ${Number(data.count) || 0} picks finished`;
          const bar = document.querySelector('.sr-picks .sr-meter span');
          if (bar) { bar.dataset.srDone = String(Number(data.done) || 0); fillMeters(); }
          say(status, Number(data.done) === Number(data.count) ? 'Every pick finished. Nicely done.' : 'Ticked off in your library.');
        } catch (error) {
          button.disabled = false;
          say(status, error.message, 'error');
        }
      });
    });
    document.querySelectorAll('[data-sr-bring-back]').forEach(button => {
      button.addEventListener('click', async () => {
        button.disabled = true;
        try {
          await api('/api/shelf-reset/bring-back', { category: button.dataset.category, item_id: Number(button.dataset.id) });
          const row = button.closest('li');
          button.replaceWith(el('span', 'sr-tick', 'Back on your list'));
          row?.classList.add('is-back');
        } catch (error) {
          button.disabled = false;
          button.textContent = 'Try again';
        }
      });
    });
  }

  // Inline style attributes are blocked by the page's CSP, so the summary bar gets its width here.
  function fillMeters() {
    document.querySelectorAll('[data-sr-all]').forEach(bar => {
      const all = Number(bar.dataset.srAll) || 0;
      const doneCount = Number(bar.dataset.srDone) || 0;
      bar.style.width = all ? `${Math.min(100, Math.round((doneCount / all) * 100))}%` : '0%';
    });
  }

  function init() {
    fillMeters();
    const root = document.querySelector('[data-sr-deck]');
    if (root) {
      loadDeck().then(data => { if (data) deck(root, data); })
        .catch(error => say(root.querySelector('[data-sr-status]'), error.message, 'error'));
    }
    wireStart();
    wireSummary();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
