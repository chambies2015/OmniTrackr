// Our year (/our-year and /our-year/<token>): start a board for a group chat, answer its questions
// with one title each, and see where the group agreed. The board page is drawn by the server;
// this file runs the title search, sends answers, and keeps the keys a browser needs to change
// what it made without an account (boards and answers both), so signing up can claim them.
(function () {
  'use strict';

  const BOARDS_KEY = 'omnitrackr_our_year_boards';
  const ANSWERS_KEY = 'omnitrackr_our_year_answers';
  const PEEK_KEY = 'omnitrackr_our_year_peek';
  const TOKEN = /^[A-Za-z0-9_-]{16,32}$/;
  const MIN_PROMPTS = 3;
  const MAX_PROMPTS = 8;
  const MIN_PICKS = 2;
  const GUEST_DAYS = 60;
  const KINDS = {
    movie: 'Film', tv: 'Show', anime: 'Anime', game: 'Game', album: 'Album', book: 'Book',
    manga: 'Manga', podcast: 'Podcast', audiobook: 'Audiobook',
  };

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

  function readList(key) {
    try {
      const value = JSON.parse(localStorage.getItem(key) || '[]');
      return Array.isArray(value) ? value.filter(item => item && TOKEN.test(item.token || '') && typeof item.key === 'string') : [];
    } catch (error) {
      return [];
    }
  }

  function writeList(key, list) {
    try {
      localStorage.setItem(key, JSON.stringify(list.slice(-24)));
    } catch (error) { /* private mode: the key lives for this page only */ }
  }

  function remember(key, entry) {
    const list = readList(key).filter(item => !(item.token === entry.token && (entry.id === undefined || item.id === entry.id)));
    list.push(entry);
    writeList(key, list);
  }

  function forget(key, test) {
    writeList(key, readList(key).filter(item => !test(item)));
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function safeImage(url) {
    return typeof url === 'string' && /^https:\/\//i.test(url) && url.length < 1000 ? url : null;
  }

  async function send(method, url, body) {
    const options = { method, headers: { Accept: 'application/json' }, credentials: 'same-origin' };
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    let data = null;
    try { data = await response.json(); } catch (error) { data = null; }
    if (!response.ok) {
      let message = 'That didn\'t work. Try again in a moment.';
      if (data && typeof data.detail === 'string') message = data.detail;
      if (response.status === 429 && !(data && typeof data.detail === 'string' && data.detail.length > 30)) {
        message = 'Too many tries in a row. Wait a minute and try again.';
      }
      const error = new Error(message);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function say(node, text, bad) {
    if (!node) return;
    node.textContent = text || '';
    node.classList.toggle('oy-status--bad', Boolean(bad));
  }

  // ---- The maker ---------------------------------------------------------

  async function claimAll() {
    const boards = readList(BOARDS_KEY).map(item => ({ token: item.token, key: item.key }));
    const answers = readList(ANSWERS_KEY).filter(item => Number.isInteger(item.id))
      .map(item => ({ token: item.token, key: item.key, id: item.id }));
    if (!boards.length && !answers.length) return null;
    try {
      const moved = await send('POST', '/api/our-year/claim', { boards: boards.slice(-12), answers: answers.slice(-12) });
      const boardTokens = new Set(moved.boards || []);
      const answerIds = new Set((moved.answers || []).map(item => item.id));
      forget(BOARDS_KEY, item => boardTokens.has(item.token));
      forget(ANSWERS_KEY, item => answerIds.has(item.id));
      return moved;
    } catch (error) {
      return null;
    }
  }

  function maker(root) {
    const form = root.querySelector('[data-oy-create]');
    const boxes = Array.from(root.querySelectorAll('[data-oy-prompt]'));
    const count = root.querySelector('[data-oy-count]');
    const start = root.querySelector('[data-oy-start]');
    const status = root.querySelector('[data-oy-status]');
    const name = root.querySelector('[data-oy-name]');
    const signedIn = root.dataset.signedIn === 'true';

    function chosen() {
      return boxes.filter(box => box.checked).map(box => box.value);
    }

    function refresh() {
      const picked = chosen().length;
      count.textContent = `${picked} picked`;
      start.disabled = picked < MIN_PROMPTS || picked > MAX_PROMPTS;
      if (picked > MAX_PROMPTS) say(status, `That's ${picked}. Untick ${picked - MAX_PROMPTS} to keep it quick to answer.`, true);
      else if (picked < MIN_PROMPTS) say(status, `Tick at least ${MIN_PROMPTS}.`, true);
      else say(status, '');
    }

    boxes.forEach(box => box.addEventListener('change', () => {
      report('our_year_started');
      refresh();
    }));
    refresh();

    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (start.disabled) return;
      start.disabled = true;
      say(status, 'Starting your board…');
      try {
        const made = await send('POST', '/api/our-year', { name: name.value, prompts: chosen() });
        if (made.key) remember(BOARDS_KEY, { token: made.token, key: made.key, name: made.name, at: Date.now() });
        window.location.assign(made.path);
      } catch (error) {
        say(status, error.message, true);
        start.disabled = false;
      }
    });

    mineList(root, signedIn);
  }

  async function mineList(root, signedIn) {
    const box = root.querySelector('[data-oy-mine]');
    const list = root.querySelector('[data-oy-mine-list]');
    if (!box || !list) return;
    let rows = [];
    if (signedIn) {
      await claimAll();
      try {
        rows = (await send('GET', '/api/our-year/mine')).boards || [];
      } catch (error) {
        rows = [];
      }
    } else {
      // A board started without an account is gone after GUEST_DAYS; don't keep listing it.
      const cutoff = Date.now() - GUEST_DAYS * 86400000;
      forget(BOARDS_KEY, item => Number.isFinite(item.at) && item.at < cutoff);
      const seen = new Set();
      readList(BOARDS_KEY).concat(readList(ANSWERS_KEY)).reverse().forEach(item => {
        if (seen.has(item.token)) return;
        seen.add(item.token);
        rows.push({ path: `/our-year/${item.token}`, name: item.name || 'A board', started: Boolean(item.started !== false && !item.id) });
      });
    }
    list.replaceChildren();
    rows.slice(0, 12).forEach(row => {
      const item = el('li', 'oy-mine__item');
      const link = el('a', '', row.name);
      link.href = row.path;
      item.append(link);
      const bits = [];
      if (row.started) bits.push('you started it');
      if (Number.isInteger(row.answers)) bits.push(`${row.answers} answered`);
      if (row.closed) bits.push('closed');
      if (bits.length) item.append(el('span', 'muted', bits.join(' · ')));
      list.append(item);
    });
    box.hidden = !rows.length;
  }

  // ---- Answering ---------------------------------------------------------

  function field(node, picks, onChange) {
    const prompt = node.dataset.oyField;
    const kind = node.dataset.kind || '';
    const input = node.querySelector('[data-oy-input]');
    const results = node.querySelector('[data-oy-results]');
    const chosenBox = node.querySelector('[data-oy-chosen]');
    const searchBox = node.querySelector('[data-oy-search]');
    let timer = null;
    let asked = 0;

    function show() {
      const tile = picks[prompt];
      chosenBox.replaceChildren();
      chosenBox.hidden = !tile;
      searchBox.hidden = Boolean(tile);
      if (!tile) return;
      const image = safeImage(tile.thumb || tile.image);
      if (image) {
        const img = el('img', 'oy-poster');
        img.src = image;
        img.alt = '';
        img.referrerPolicy = 'no-referrer';
        img.width = 60;
        img.height = 80;
        chosenBox.append(img);
      } else {
        chosenBox.append(el('span', `oy-poster oy-poster--text oy-kind--${tile.kind}`, (KINDS[tile.kind] || '?').slice(0, 1)));
      }
      const text = el('div', 'oy-chosen__text');
      text.append(el('strong', '', tile.title));
      text.append(el('span', 'muted', [KINDS[tile.kind], tile.creator, tile.year].filter(Boolean).join(' · ')));
      chosenBox.append(text);
      const change = el('button', 'oy-textbtn', 'Change');
      change.type = 'button';
      change.setAttribute('aria-label', `Change your answer to ${node.querySelector('strong').textContent}`);
      change.addEventListener('click', () => {
        delete picks[prompt];
        show();
        onChange();
        input.value = '';
        input.focus();
      });
      chosenBox.append(change);
    }

    function choose(tile) {
      picks[prompt] = tile;
      results.hidden = true;
      results.replaceChildren();
      show();
      onChange();
    }

    function custom(text) {
      const wrap = el('div', 'oy-custom');
      const typed = text.replace(/\s+/g, ' ').trim().slice(0, 200);
      if (kind) {
        const button = el('button', 'oy-result oy-result--custom', `Use "${typed}"`);
        button.type = 'button';
        button.addEventListener('click', () => choose({ title: typed, kind, year: null, image: null }));
        wrap.append(button);
        return wrap;
      }
      wrap.append(el('span', 'muted', `Not listed? Add "${typed}" as a`));
      Object.keys(KINDS).slice(0, 6).forEach(key => {
        const button = el('button', 'oy-chip', KINDS[key].toLowerCase());
        button.type = 'button';
        button.addEventListener('click', () => choose({ title: typed, kind: key, year: null, image: null }));
        wrap.append(button);
      });
      return wrap;
    }

    async function search() {
      const text = input.value.trim();
      const mine = ++asked;
      if (text.length < 2) {
        results.hidden = true;
        results.replaceChildren();
        return;
      }
      let rows = [];
      try {
        const url = `/api/top-nine/search?q=${encodeURIComponent(text)}${kind ? `&kind=${kind}` : ''}`;
        rows = (await send('GET', url)).results || [];
      } catch (error) {
        rows = [];
      }
      if (mine !== asked) return;
      results.replaceChildren();
      rows.slice(0, 6).forEach(row => {
        const button = el('button', 'oy-result');
        button.type = 'button';
        const image = safeImage(row.thumb);
        if (image) {
          const img = el('img', 'oy-result__img');
          img.src = image;
          img.alt = '';
          img.loading = 'lazy';
          img.referrerPolicy = 'no-referrer';
          button.append(img);
        } else {
          button.append(el('span', `oy-result__img oy-poster--text oy-kind--${row.kind}`, (KINDS[row.kind] || '?').slice(0, 1)));
        }
        const words = el('span', 'oy-result__text');
        words.append(el('strong', '', row.title));
        words.append(el('span', 'muted', [row.label, row.creator, row.year].filter(Boolean).join(' · ')));
        button.append(words);
        button.addEventListener('click', () => choose({
          title: row.title, kind: row.kind, year: row.year, slug: row.slug, creator: row.creator,
          image: safeImage(row.image), thumb: image,
        }));
        results.append(button);
      });
      results.append(custom(text));
      results.hidden = false;
    }

    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(search, 220);
    });
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter') {
        event.preventDefault();
        clearTimeout(timer);
        search();
      }
      if (event.key === 'Escape') {
        results.hidden = true;
      }
    });
    show();
    return { show, prompt };
  }

  function board(root) {
    const token = root.dataset.token;
    const signedIn = root.dataset.signedIn === 'true';
    const owner = root.dataset.owner === 'true';
    const closed = root.dataset.closed === 'true';
    // Full: no room for a new answer, though someone who already answered can still change theirs.
    const full = root.dataset.full === 'true';
    const people = Number(root.dataset.people) || 0;
    const path = `/our-year/${token}`;
    const form = root.querySelector('[data-oy-answer]');
    const formTitle = root.querySelector('[data-oy-form-title]');
    const person = root.querySelector('[data-oy-person]');
    const submit = root.querySelector('[data-oy-submit]');
    const cancel = root.querySelector('[data-oy-cancel]');
    const formStatus = root.querySelector('[data-oy-form-status]');
    const you = root.querySelector('[data-oy-you]');
    const youName = root.querySelector('[data-oy-you-name]');
    const cta = root.querySelector('[data-oy-cta]');
    const gate = root.querySelector('[data-oy-gate]');
    const body = root.querySelector('[data-oy-board-body]');
    const shareStatus = root.querySelector('[data-oy-share-status]');
    const ownerBox = root.querySelector('[data-oy-owner]');
    const picks = {};
    let editing = null;
    let answered = root.dataset.answered === 'true';
    const boardEntry = readList(BOARDS_KEY).find(item => item.token === token);
    const boardKey = boardEntry ? boardEntry.key : null;
    const answerEntry = readList(ANSWERS_KEY).find(item => item.token === token);

    if (!signedIn && answerEntry) {
      answered = true;
      if (youName) youName.textContent = answerEntry.name || '';
    }
    if ((owner || boardKey) && ownerBox) ownerBox.hidden = false;
    const isOwner = owner || Boolean(boardKey);

    const fields = form ? Array.from(form.querySelectorAll('[data-oy-field]')).map(node => field(node, picks, ready)) : [];

    function ready() {
      if (!submit) return;
      const count = Object.keys(picks).length;
      const needed = Math.min(MIN_PICKS, fields.length);
      submit.disabled = count < needed;
      submit.textContent = editing ? 'Save my answers' : (count ? `Add my answers (${count})` : 'Add my answers');
    }

    function layout() {
      if (form) form.hidden = closed || (answered && !editing) || (full && !answered);
      if (you) you.hidden = !answered || Boolean(editing);
      if (cta) cta.hidden = signedIn || !answered;
      const gated = !answered && !isOwner && people > 0 && !peeked();
      if (gate) gate.hidden = !gated;
      if (body) body.hidden = gated;
    }

    function peeked() {
      try { return sessionStorage.getItem(PEEK_KEY) === token; } catch (error) { return false; }
    }

    ready();
    layout();

    // A guest's answer is only remembered in this browser. If the person who started the board
    // took it off (or it was taken back from another tab), the browser still has the key; without
    // this check the page said "You answered" and hid the form, so they couldn't answer again.
    if (!signedIn && answerEntry) {
      send('POST', `/api/our-year/${token}/me`, { key: answerEntry.key, answer_id: answerEntry.id })
        .then(data => {
          if (data && data.mine) {
            if (youName) youName.textContent = data.mine.name || '';
            return;
          }
          forget(ANSWERS_KEY, item => item.token === token);
          answered = false;
          layout();
        })
        .catch(() => { /* offline or rate limited: keep what the browser remembers */ });
    }

    const peek = root.querySelector('[data-oy-peek]');
    if (peek) peek.addEventListener('click', () => {
      try { sessionStorage.setItem(PEEK_KEY, token); } catch (error) { /* this view only */ }
      report('our_year_peeked');
      gate.hidden = true;
      body.hidden = false;
    });

    if (form) form.addEventListener('submit', async event => {
      event.preventDefault();
      if (submit.disabled) return;
      submit.disabled = true;
      say(formStatus, 'Adding your answers…');
      const payload = { name: person.value, picks: {} };
      Object.keys(picks).forEach(prompt => {
        const tile = picks[prompt];
        payload.picks[prompt] = { title: tile.title, kind: tile.kind, year: tile.year || null, slug: tile.slug || null,
          creator: tile.creator || null, image: tile.image || null };
      });
      if (editing && editing.key) {
        payload.key = editing.key;
        payload.answer_id = editing.id;
      }
      try {
        const saved = await send('POST', `/api/our-year/${token}/answers`, payload);
        if (saved.key) remember(ANSWERS_KEY, { token, id: saved.id, key: saved.key, name: saved.name, at: Date.now() });
        else if (editing && editing.key) remember(ANSWERS_KEY, { token, id: saved.id, key: editing.key, name: saved.name, at: Date.now() });
        window.location.hash = 'board';
        window.location.reload();
      } catch (error) {
        say(formStatus, error.message, true);
        ready();
      }
    });

    async function loadMine() {
      const entry = readList(ANSWERS_KEY).find(item => item.token === token);
      const data = await send('POST', `/api/our-year/${token}/me`, entry ? { key: entry.key, answer_id: entry.id } : {});
      return { mine: data.mine, entry };
    }

    const edit = root.querySelector('[data-oy-edit]');
    if (edit) edit.addEventListener('click', async () => {
      try {
        const { mine, entry } = await loadMine();
        if (!mine) {
          say(formStatus, 'Your answers couldn\'t be found from this browser.', true);
          return;
        }
        editing = { id: mine.id, key: entry ? entry.key : null };
        Object.keys(picks).forEach(prompt => delete picks[prompt]);
        Object.assign(picks, mine.picks || {});
        person.value = mine.name;
        fields.forEach(item => item.show());
        formTitle.textContent = 'Change your answers';
        cancel.hidden = false;
        layout();
        ready();
        form.scrollIntoView({ block: 'start' });
      } catch (error) {
        say(formStatus, error.message, true);
      }
    });
    if (cancel) cancel.addEventListener('click', () => {
      editing = null;
      cancel.hidden = true;
      formTitle.textContent = 'Add your answers';
      layout();
    });

    const takeBack = root.querySelector('[data-oy-takeback]');
    if (takeBack) takeBack.addEventListener('click', async () => {
      if (takeBack.dataset.armed !== 'true') {
        takeBack.dataset.armed = 'true';
        takeBack.textContent = 'Press again to take your answers off';
        return;
      }
      try {
        const { mine, entry } = await loadMine();
        if (!mine) throw new Error('Your answers couldn\'t be found from this browser.');
        await send('DELETE', `/api/our-year/${token}/answers/${mine.id}`, entry ? { key: entry.key } : {});
        forget(ANSWERS_KEY, item => item.token === token);
        window.location.reload();
      } catch (error) {
        takeBack.textContent = error.message;
      }
    });

    const keep = root.querySelector('[data-oy-keep]');
    if (keep) keep.addEventListener('click', async () => {
      keep.disabled = true;
      try {
        const result = await send('POST', `/api/our-year/${token}/keep`);
        const added = result.added.length;
        keep.textContent = added ? `Added ${added} to your library` : 'Already in your library';
      } catch (error) {
        keep.textContent = error.message;
        keep.disabled = false;
      }
    });

    const signup = root.querySelector('[data-oy-signup]');
    if (signup) signup.addEventListener('click', () => report('our_year_signup_clicked'));

    // Sharing.
    const url = `${window.location.origin}${path}`;
    root.querySelectorAll('[data-oy-copy]').forEach(copy => copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(url);
        copy.textContent = 'Link copied';
        say(shareStatus, 'Link copied. Paste it into the group chat.');
      } catch (error) {
        say(shareStatus, url);
      }
      report('our_year_shared');
    }));
    const share = root.querySelector('[data-oy-share]');
    if (share && typeof navigator.share === 'function') {
      share.hidden = false;
      share.addEventListener('click', async () => {
        try {
          await navigator.share({ title: document.title, text: 'Answer with one title each and see who agrees:', url });
          report('our_year_shared');
        } catch (error) { /* closed the sheet */ }
      });
    }
    const save = root.querySelector('[data-oy-save]');
    if (save) save.addEventListener('click', () => report('our_year_saved'));

    // The person who started the board.
    root.querySelectorAll('[data-oy-remove]').forEach(button => {
      button.hidden = !isOwner;
      button.addEventListener('click', async () => {
        if (button.dataset.armed !== 'true') {
          button.dataset.armed = 'true';
          button.textContent = 'Remove?';
          return;
        }
        try {
          await send('DELETE', `/api/our-year/${token}/answers/${button.dataset.oyRemove}`, { board_key: boardKey });
          window.location.reload();
        } catch (error) {
          button.textContent = '!';
          button.title = error.message;
        }
      });
    });
    const closer = root.querySelector('[data-oy-close]');
    if (closer) closer.addEventListener('click', async () => {
      try {
        await send('PATCH', `/api/our-year/${token}`, { closed: closer.dataset.oyClose === 'true', key: boardKey });
        window.location.reload();
      } catch (error) {
        closer.textContent = error.message;
      }
    });
    const remove = root.querySelector('[data-oy-delete]');
    if (remove) remove.addEventListener('click', async () => {
      if (remove.dataset.armed !== 'true') {
        remove.dataset.armed = 'true';
        remove.textContent = 'Press again to delete it for everyone';
        return;
      }
      try {
        await send('DELETE', `/api/our-year/${token}`, { key: boardKey });
        forget(BOARDS_KEY, item => item.token === token);
        window.location.assign('/our-year');
      } catch (error) {
        remove.textContent = error.message;
      }
    });

    // Back from signing up: what this browser made moves into the account, then the page redraws as theirs.
    if (signedIn && (readList(BOARDS_KEY).length || readList(ANSWERS_KEY).length)) {
      claimAll().then(moved => {
        if (moved && ((moved.boards || []).includes(token) || (moved.answers || []).some(item => item.token === token))) {
          window.location.reload();
        }
      });
    }
  }

  function init() {
    const makerRoot = document.getElementById('ourYear');
    if (makerRoot) maker(makerRoot);
    const boardRoot = document.getElementById('ourYearBoard');
    if (boardRoot) board(boardRoot);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
