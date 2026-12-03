// December bingo (/holidays/bingo, app/routers/bingo.py). The server draws the page and the member's card;
// this script sends the browser's time zone, redraws the card from /api/bingo/<year>, stamps squares and lines
// that are new since the last look, and handles Start, sharing, invites and the friends switch. It also runs the
// "Add and play" button on an invite page. Server text is only ever set as textContent.
(function () {
  'use strict';

  const LETTERS = 'BINGO';

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function zone() {
    const minutes = -new Date().getTimezoneOffset();
    return Number.isFinite(minutes) ? Math.max(-840, Math.min(840, Math.round(minutes))) : 0;
  }

  function beacon(event) {
    try {
      if (navigator.sendBeacon) {
        navigator.sendBeacon('/api/funnel', new Blob([JSON.stringify({ event })], { type: 'application/json' }));
      }
    } catch (error) { /* counting is optional */ }
  }

  async function send(method, url, body) {
    const response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data && typeof data.detail === 'string' ? data.detail : 'Something went wrong. Try again.');
    return data;
  }

  function reducedMotion() {
    try { return window.matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (error) { return false; }
  }

  function plural(count, one, many) {
    return `${count} ${count === 1 ? one : many}`;
  }

  // The same markup as grid_html in app/routers/bingo.py.
  function grid(cells, label, highlight) {
    const board = el('div', 'bg-board');
    const letters = el('div', 'bg-letters');
    letters.setAttribute('aria-hidden', 'true');
    for (const letter of LETTERS) letters.appendChild(el('span', null, letter));
    board.appendChild(letters);
    const list = el('ol', 'bg-grid');
    list.setAttribute('aria-label', label);
    const next = new Set(highlight || []);
    for (const cell of cells) {
      const classes = ['bg-cell'];
      if (cell.free) classes.push('bg-cell--free');
      if (cell.done) classes.push('bg-cell--done');
      if (cell.new) classes.push('bg-cell--new');
      if (next.has(cell.position)) classes.push('bg-cell--next');
      const item = el('li', classes.join(' '));
      item.dataset.bingoPos = String(cell.position);
      item.dataset.bingoKey = String(cell.key || '');
      const key = typeof cell.key === 'string' && /^[a-z0-9]{1,20}$/.test(cell.key) ? cell.key : '';
      const body = key && !cell.free ? el('a', 'bg-cell__link') : el('span', 'bg-cell__link');
      if (key && !cell.free) {
        body.href = `#square-${key}`;
        body.title = cell.label || '';
      }
      if (cell.short) {
        const short = el('span', 'bg-cell__label', cell.short);
        short.setAttribute('aria-hidden', 'true');
        body.appendChild(short);
      }
      if (cell.tally) {
        const tally = el('span', 'bg-cell__count', cell.tally);
        tally.setAttribute('aria-hidden', 'true');
        body.appendChild(tally);
      }
      const state = cell.free ? 'free' : (cell.done ? 'filled' : 'not yet');
      body.appendChild(el('span', 'bg-sr', [cell.label, cell.progress, state].filter(Boolean).join(', ')));
      item.appendChild(body);
      const stamp = el('span', 'bg-cell__stamp');
      stamp.setAttribute('aria-hidden', 'true');
      item.appendChild(stamp);
      list.appendChild(item);
    }
    board.appendChild(list);
    return board;
  }

  // A friend's card has no square names, so it is one picture to a screen reader (the same as grid_html).
  function miniGrid(mask, name) {
    const board = el('div', 'bg-board bg-board--mini');
    const list = el('ol', 'bg-grid');
    list.setAttribute('aria-hidden', 'true');
    let done = 0;
    for (let position = 0; position < 25; position += 1) {
      const on = (mask >> position) & 1;
      if (on && position !== 12) done += 1;
      list.appendChild(el('li', `bg-cell${position === 12 ? ' bg-cell--free' : ''}${on ? ' bg-cell--done' : ''}`));
    }
    board.setAttribute('role', 'img');
    board.setAttribute('aria-label', `${name ? `${name}'s card` : 'Their card'}: ${done} of 24 squares filled`);
    board.appendChild(list);
    return board;
  }

  function friendsList(rows) {
    if (!Array.isArray(rows) || !rows.length) {
      return el('p', 'bg-friends__empty', 'None of your friends has a card yet. Send someone the invite link and you\'ll see their card here as it fills in.');
    }
    const list = el('ul', 'bg-friends__list');
    for (const row of rows) {
      const item = el('li', 'bg-friend');
      item.appendChild(miniGrid(Number(row.mask) || 4096, typeof row.name === 'string' ? row.name : ''));
      const text = el('div');
      const link = el('a', 'bg-friend__name', row.name);
      link.href = typeof row.profile === 'string' && /^\/u\/[A-Za-z0-9_.-]{1,40}$/.test(row.profile) ? row.profile : '#friends';
      text.appendChild(link);
      text.appendChild(el('p', 'bg-friend__counts',
        `${plural(row.squares, 'square', 'squares')}, ${row.full ? 'full house' : plural(row.lines, 'line', 'lines')}`));
      item.appendChild(text);
      list.appendChild(item);
    }
    return list;
  }

  async function shareLink(url, title, text, status) {
    if (navigator.share) {
      try { await navigator.share({ title, text, url }); return 'shared'; } catch (error) { if (error && error.name === 'AbortError') return 'cancelled'; }
    }
    try {
      await navigator.clipboard.writeText(url);
      return 'copied';
    } catch (error) {
      if (status) status.textContent = `The link: ${url}`;
      return 'shown';
    }
  }

  // ---------------------------------------------------------------- the page

  function initPage(root) {
    const year = Number(root.dataset.bingoYear);
    if (!Number.isInteger(year)) return;
    const member = root.dataset.bingoMember === '1';
    const started = root.dataset.bingoStarted === '1';
    const status = () => root.querySelector('[data-bingo-status]');
    let busy = false;

    function apply(data) {
      if (!data || !data.started) return;
      const mine = root.querySelector('[data-bingo-mine]');
      if (!mine) return;
      const headline = mine.querySelector('[data-bingo-headline]');
      if (headline) headline.textContent = data.headline || '';
      const summary = mine.querySelector('[data-bingo-summary]');
      if (summary) {
        let text = `${plural(data.lines, 'line', 'lines')} of ${data.lines_total || 12}`;
        // With no line yet the heading already gives the square count.
        if (data.lines || data.full) text = `${plural(data.squares, 'square', 'squares')} of 24 · ${text}`;
        if (data.playing) text += ` · ${plural(data.days_left, 'day', 'days')} left`;
        summary.textContent = text;
      }
      const next = mine.querySelector('[data-bingo-next]');
      if (next) {
        if (data.full) next.textContent = 'Every square is filled. That\'s a full house, and the gold Bingo badge.';
        else if (!data.playing) next.textContent = 'December is over. Your card stays here as it ended.';
        else next.textContent = data.next || '';
      }
      const holder = mine.querySelector('[data-bingo-grid]');
      if (holder && Array.isArray(data.cells)) {
        const highlight = data.playing && data.closest ? data.closest.positions : [];
        holder.replaceChildren(grid(data.cells, 'Your bingo card, row by row', highlight));
      }
      const stretch = mine.querySelector('[data-bingo-stretch]');
      const cell = Array.isArray(data.cells) ? data.cells.find(item => item.key === 'stretch' && item.hint) : null;
      if (stretch) {
        let words = '';
        if (cell && cell.hint.startsWith('For you: ')) {
          words = (cell.hint.match(/,/g) || []).length >= 7
            ? 'For "A format you rarely use", any format counts for now: you had finished fewer than three titles in each before December.'
            : `For "A format you rarely use": ${cell.hint.slice(9)}.`;
        }
        stretch.textContent = words;
      }
      const friends = root.querySelector('[data-bingo-friends]');
      if (friends) friends.replaceChildren(friendsList(data.friends));
      celebrate(mine, data);
    }

    // The same words as news_words in app/routers/bingo.py.
    function news(data) {
      const fresh = Array.isArray(data.cells) ? data.cells.filter(cell => cell.new).length : 0;
      const parts = [];
      if (data.new_lines > 0) parts.push(data.full ? 'a full house' : plural(data.new_lines, 'line', 'lines'));
      if (fresh) parts.push(plural(fresh, 'square', 'squares'));
      return parts.length ? `New since you last looked: ${parts.join(' and ')}.` : '';
    }

    function celebrate(mine, data) {
      const text = news(data);
      let box = mine.querySelector('[data-bingo-celebrate]');
      if (text) {
        if (!box) {
          box = el('p', 'bg-celebrate');
          box.dataset.bingoCelebrate = '';
          box.setAttribute('role', 'status');
          const summary = mine.querySelector('[data-bingo-summary]');
          if (summary) summary.after(box);
        }
        box.textContent = text;
        if (!reducedMotion()) box.classList.add('bg-celebrate--pop');
      } else if (box) {
        box.remove();
      }
      if (text) markSeen();
    }

    // Leave the stamps up long enough to be seen, then remember them as seen.
    function markSeen() {
      window.setTimeout(() => { send('POST', `/api/bingo/${year}/seen`).catch(() => {}); }, 2500);
    }

    async function load() {
      try {
        apply(await send('GET', `/api/bingo/${year}?tz=${encodeURIComponent(zone())}`));
      } catch (error) { /* the server-drawn card stays */ }
    }

    root.addEventListener('click', async event => {
      const target = event.target;
      if (!target || !target.closest) return;
      if (target.closest('[data-bingo-signup]')) { beacon('bingo_signup_clicked'); return; }
      const startButton = target.closest('[data-bingo-start]');
      if (startButton && member && !busy) {
        busy = true;
        startButton.disabled = true;
        try {
          await send('POST', `/api/bingo/${year}/start`, { tz: zone() });
          window.location.hash = 'card';
          window.location.reload();
        } catch (error) {
          if (status()) status().textContent = error.message;
          startButton.disabled = false;
        } finally {
          busy = false;
        }
        return;
      }
      const shareButton = target.closest('[data-bingo-share]');
      if (shareButton && member && !busy) {
        busy = true;
        try {
          const data = await send('POST', `/api/bingo/${year}/share`);
          const result = await shareLink(data.url, 'My December bingo card', 'My December bingo card on OmniTrackr', status());
          if (status() && result === 'copied') status().textContent = 'Link copied. It shows which squares you filled, never the titles.';
          if (status() && result === 'shared') status().textContent = 'Shared. The link shows which squares you filled, never the titles.';
          if (!root.querySelector('[data-bingo-unshare]')) {
            const line = el('p', 'bg-shared', 'Your card has a share link. ');
            const off = el('button', 'bg-link', 'Turn the link off');
            off.type = 'button';
            off.dataset.bingoUnshare = '';
            line.appendChild(off);
            const toggle = root.querySelector('.bg-toggle');
            if (toggle) toggle.after(line);
          }
        } catch (error) {
          if (status()) status().textContent = error.message;
        } finally {
          busy = false;
        }
        return;
      }
      const unshare = target.closest('[data-bingo-unshare]');
      if (unshare && member && !busy) {
        busy = true;
        try {
          await send('DELETE', `/api/bingo/${year}/share`);
          const line = unshare.closest('.bg-shared');
          if (line) line.remove();
          if (status()) status().textContent = 'The share link is off. Anyone who opens it now gets a page saying so.';
        } catch (error) {
          if (status()) status().textContent = error.message;
        } finally {
          busy = false;
        }
        return;
      }
      const invite = target.closest('[data-bingo-invite]');
      if (invite && member && !busy) {
        busy = true;
        try {
          const data = await send('POST', `/api/bingo/${year}/invite`);
          const result = await shareLink(data.url, 'December bingo', data.text, status());
          if (status() && result === 'copied') status().textContent = 'Invite link copied. When a friend signs up from it, you become friends and see each other\'s cards.';
          if (status() && result === 'shared') status().textContent = 'Sent. When they sign up from the link, you become friends.';
        } catch (error) {
          if (status()) status().textContent = error.message;
        } finally {
          busy = false;
        }
      }
    });

    root.addEventListener('change', async event => {
      const box = event.target && event.target.closest && event.target.closest('[data-bingo-friends-see]');
      if (!box || !member) return;
      try {
        const data = await send('PUT', `/api/bingo/${year}/friends`, { on: box.checked });
        box.checked = Boolean(data.friends_see);
        if (status()) status().textContent = box.checked ? 'Friends who play can see your card again.' : 'Your card is hidden from friends.';
      } catch (error) {
        box.checked = !box.checked;
        if (status()) status().textContent = error.message;
      }
    });

    // The server has just drawn the card, so it is only counted again when this browser's time zone differs
    // from the card's (the two day squares use it). Otherwise the drawn news just needs marking as seen.
    if (member && started) {
      const drawnZone = Number(root.dataset.bingoTz);
      if (!Number.isFinite(drawnZone) || drawnZone !== zone()) {
        load();
      } else if (root.querySelector('[data-bingo-celebrate]')) {
        const box = root.querySelector('[data-bingo-celebrate]');
        if (!reducedMotion()) box.classList.add('bg-celebrate--pop');
        markSeen();
      }
    }
  }

  // ---------------------------------------------------------------- an invite page

  function initInvite(root) {
    root.addEventListener('click', async event => {
      const target = event.target;
      if (!target || !target.closest) return;
      if (target.closest('[data-bingo-signup]')) { beacon('bingo_signup_clicked'); return; }
      const accept = target.closest('[data-bingo-accept]');
      if (!accept) return;
      const status = root.querySelector('[data-bingo-status]');
      const token = accept.dataset.bingoAccept || '';
      if (!/^[A-Za-z0-9_-]{16,32}$/.test(token)) return;
      accept.disabled = true;
      try {
        await send('POST', `/api/friends/invite/${token}/accept`);
        window.location.href = '/holidays/bingo#friends';
      } catch (error) {
        accept.disabled = false;
        if (status) status.textContent = error.message;
      }
    });
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { grid, miniGrid, friendsList, zone, plural };
  }
  if (typeof document === 'undefined') return;

  function init() {
    const root = document.querySelector('article.bg-page');
    if (!root) return;
    if (root.classList.contains('bg-page--invite')) initInvite(root);
    else initPage(root);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
