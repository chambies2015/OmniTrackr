// Call it (/predictions and /predictions/<token>): make your calls for the year, start or join a
// league, and keep score. The pages are drawn by the server; this file runs the title search,
// sends calls, and keeps the keys a browser needs to change what it made without an account
// (leagues and calls both), so signing up can claim them.
(function () {
  'use strict';

  const LEAGUES_KEY = 'omnitrackr_predictions_leagues';
  const BALLOTS_KEY = 'omnitrackr_predictions_ballots';
  const LAST_KEY = 'omnitrackr_predictions_last';
  const PEEK_KEY = 'omnitrackr_predictions_peek';
  const TOKEN = /^[A-Za-z0-9_-]{16,32}$/;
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
    const list = readList(key).filter(item => item.token !== entry.token);
    list.push(entry);
    writeList(key, list);
  }

  function forget(key, test) {
    writeList(key, readList(key).filter(item => !test(item)));
  }

  function readLast() {
    try {
      const value = JSON.parse(localStorage.getItem(LAST_KEY) || 'null');
      return value && typeof value === 'object' && value.picks && typeof value.picks === 'object' ? value : null;
    } catch (error) {
      return null;
    }
  }

  function writeLast(value) {
    try { localStorage.setItem(LAST_KEY, JSON.stringify(value)); } catch (error) { /* fine */ }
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
    node.classList.toggle('ci-status--bad', Boolean(bad));
  }

  async function claimAll() {
    const leagues = readList(LEAGUES_KEY).map(item => ({ token: item.token, key: item.key }));
    const ballots = readList(BALLOTS_KEY).filter(item => Number.isInteger(item.id))
      .map(item => ({ token: item.token, key: item.key, id: item.id }));
    if (!leagues.length && !ballots.length) return null;
    try {
      const moved = await send('POST', '/api/predictions/claim', { leagues: leagues.slice(-12), ballots: ballots.slice(-12) });
      const leagueTokens = new Set(moved.leagues || []);
      const ballotIds = new Set((moved.ballots || []).map(item => item.id));
      forget(LEAGUES_KEY, item => leagueTokens.has(item.token));
      forget(BALLOTS_KEY, item => ballotIds.has(item.id));
      return moved;
    } catch (error) {
      return null;
    }
  }

  // ---- One question's title picker ---------------------------------------

  function poster(tile) {
    const image = safeImage(tile.thumb || tile.image);
    if (image) {
      const img = el('img', 'ci-poster');
      img.src = image;
      img.alt = '';
      img.referrerPolicy = 'no-referrer';
      img.width = 48;
      img.height = 64;
      return img;
    }
    return el('span', `ci-poster ci-poster--text ci-kind--${tile.kind}`, (KINDS[tile.kind] || '?').slice(0, 1));
  }

  function field(node, picks, onChange) {
    const question = node.dataset.ciField;
    const kind = node.dataset.kind || '';
    const open = node.dataset.open !== 'false';
    const input = node.querySelector('[data-ci-input]');
    const results = node.querySelector('[data-ci-results]');
    const chosenBox = node.querySelector('[data-ci-chosen]');
    const searchBox = node.querySelector('[data-ci-search]');
    const label = (node.querySelector('strong') || {}).textContent || 'this question';
    let timer = null;
    let asked = 0;

    function show() {
      const tile = picks[question];
      chosenBox.replaceChildren();
      chosenBox.hidden = !tile;
      if (searchBox) searchBox.hidden = Boolean(tile);
      if (!tile) return;
      chosenBox.append(poster(tile));
      const text = el('div', 'ci-chosen__text');
      text.append(el('strong', '', tile.title));
      text.append(el('span', 'muted', [KINDS[tile.kind], tile.creator, tile.year].filter(Boolean).join(' · ')));
      chosenBox.append(text);
      if (!open) return;
      const change = el('button', 'ci-textbtn', 'Change');
      change.type = 'button';
      change.setAttribute('aria-label', `Change your call for ${label}`);
      change.addEventListener('click', () => {
        delete picks[question];
        show();
        onChange();
        input.value = '';
        input.focus();
      });
      chosenBox.append(change);
    }

    function choose(tile) {
      picks[question] = tile;
      results.hidden = true;
      results.replaceChildren();
      show();
      onChange();
      report('predictions_started');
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
        rows = (await send('GET', `/api/top-nine/search?q=${encodeURIComponent(text)}&kind=${kind}`)).results || [];
      } catch (error) {
        rows = [];
      }
      if (mine !== asked) return;
      results.replaceChildren();
      rows.slice(0, 5).forEach(row => {
        const button = el('button', 'ci-result');
        button.type = 'button';
        button.append(poster({ kind: row.kind, thumb: row.thumb }));
        const words = el('span', 'ci-result__text');
        words.append(el('strong', '', row.title));
        words.append(el('span', 'muted', [row.label, row.creator, row.year].filter(Boolean).join(' · ')));
        button.append(words);
        button.addEventListener('click', () => choose({
          title: row.title, kind: row.kind, year: row.year, slug: row.slug, creator: row.creator,
          image: safeImage(row.image), thumb: safeImage(row.thumb),
        }));
        results.append(button);
      });
      // Most of next year isn't out yet, so plenty of calls won't be in the list.
      const typed = text.replace(/\s+/g, ' ').slice(0, 200);
      const custom = el('button', 'ci-result ci-result--custom', `Call "${typed}"`);
      custom.type = 'button';
      custom.addEventListener('click', () => choose({ title: typed, kind, year: null, image: null }));
      results.append(custom);
      results.hidden = false;
    }

    if (input) {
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
        if (event.key === 'Escape') results.hidden = true;
      });
    }
    show();
    return { show, question, open };
  }

  function ballotForm(form, onReady) {
    const picks = {};
    const fields = Array.from(form.querySelectorAll('[data-ci-field]')).map(node => field(node, picks, ready));
    const submit = form.querySelector('[data-ci-submit]');
    const label = submit ? submit.textContent : '';
    const openCount = fields.filter(item => item.open).length;

    // New calls only count open questions. Changing calls also counts the locked ones the server keeps,
    // so three calls with one locked can still be changed.
    function freshCount() {
      return fields.filter(item => picks[item.question] && (item.open || keepingLocked)).length;
    }
    let keepingLocked = false;

    function ready() {
      if (!submit) return;
      const count = freshCount();
      submit.disabled = count < Math.min(3, openCount);
      submit.textContent = count ? `${label} (${count})` : label;
      if (onReady) onReady(count);
    }

    function fill(source, wildcard, name, keepLocked) {
      Object.keys(picks).forEach(key => delete picks[key]);
      keepingLocked = Boolean(keepLocked);
      // Calls copied from another league leave out questions that have locked: the server drops them anyway.
      fields.forEach(item => {
        if (source && source[item.question] && (item.open || keepingLocked)) picks[item.question] = source[item.question];
      });
      fields.forEach(item => item.show());
      const wild = form.querySelector('[data-ci-wild]');
      if (wild && typeof wildcard === 'string') wild.value = wildcard;
      const person = form.querySelector('[data-ci-person]');
      if (person && name && !person.value) person.value = name;
      ready();
    }

    function payload() {
      const out = { name: form.querySelector('[data-ci-person]').value, picks: {} };
      const wild = form.querySelector('[data-ci-wild]');
      if (wild) out.wildcard = wild.value;
      Object.keys(picks).forEach(question => {
        const tile = picks[question];
        out.picks[question] = { title: tile.title, kind: tile.kind, year: tile.year || null, slug: tile.slug || null,
          creator: tile.creator || null, image: tile.image || null };
      });
      return out;
    }

    function rememberLast() {
      const data = payload();
      writeLast({ picks, wildcard: data.wildcard || '', name: data.name });
    }

    ready();
    return { picks, fill, payload, ready, submit, rememberLast };
  }

  // ---- The hub -------------------------------------------------------------

  function hub(root) {
    const form = root.querySelector('[data-ci-form]');
    const status = root.querySelector('[data-ci-form-status]');
    const signedIn = root.dataset.signedIn === 'true';
    mineList(root, signedIn);
    admin(root);
    if (!form) return;
    const ballot = ballotForm(form);
    const last = readLast();
    if (!signedIn && last) ballot.fill(last.picks, last.wildcard, last.name);

    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (ballot.submit.disabled) return;
      ballot.submit.disabled = true;
      say(status, 'Locking in your calls…');
      const body = ballot.payload();
      const league = form.querySelector('[data-ci-league]');
      if (league) body.league = league.value;
      try {
        const made = await send('POST', '/api/predictions', body);
        if (made.key) remember(LEAGUES_KEY, { token: made.token, key: made.key, name: made.name, at: Date.now() });
        if (made.ballot && made.ballot.key) {
          remember(BALLOTS_KEY, { token: made.token, id: made.ballot.id, key: made.ballot.key, name: made.ballot.name,
            league: made.name, at: Date.now() });
        }
        ballot.rememberLast();
        window.location.assign(`${made.path}#share`);
      } catch (error) {
        say(status, error.message, true);
        ballot.ready();
      }
    });

    if (signedIn) {
      send('GET', '/api/predictions/mine').then(data => {
        if (data && data.latest && !Object.keys(ballot.picks).length) {
          ballot.fill(data.latest.picks, data.latest.wildcard || '', data.latest.name);
        }
      }).catch(() => { /* the form still works empty */ });
    }
  }

  async function mineList(root, signedIn) {
    const box = root.querySelector('[data-ci-mine]');
    const list = root.querySelector('[data-ci-mine-list]');
    if (!box || !list) return;
    let rows = [];
    if (signedIn) {
      await claimAll();
      try {
        rows = (await send('GET', '/api/predictions/mine')).leagues || [];
      } catch (error) {
        rows = [];
      }
    } else {
      const seen = new Set();
      readList(LEAGUES_KEY).concat(readList(BALLOTS_KEY)).reverse().forEach(item => {
        if (seen.has(item.token)) return;
        seen.add(item.token);
        rows.push({ path: `/predictions/${item.token}`, name: item.league || item.name || 'A league' });
      });
    }
    list.replaceChildren();
    rows.slice(0, 12).forEach(row => {
      const item = el('li', 'ci-mine__item');
      const link = el('a', '', row.name);
      link.href = row.path;
      item.append(link);
      const bits = [];
      if (Number.isInteger(row.people)) bits.push(`${row.people} playing`);
      if (Number.isInteger(row.place) && row.points) bits.push(`you're #${row.place}`);
      if (row.started) bits.push('you started it');
      if (bits.length) item.append(el('span', 'muted', bits.join(' · ')));
      list.append(item);
    });
    box.hidden = !rows.length;
  }

  function admin(root) {
    const status = root.querySelector('[data-ci-admin-status]');
    root.querySelectorAll('[data-ci-admin-save]').forEach(button => button.addEventListener('click', async () => {
      const question = button.dataset.ciAdminSave;
      const input = root.querySelector(`[data-ci-admin="${question}"]`);
      const answers = input.value.split(';').map(part => part.trim()).filter(Boolean);
      button.disabled = true;
      try {
        const saved = await send('POST', '/api/predictions/results', { question, answers });
        say(status, saved.answers.length
          ? `Saved. ${saved.told ? `${saved.told} members told.` : ''}`
          : 'Cleared.');
      } catch (error) {
        say(status, error.message, true);
      }
      button.disabled = false;
    }));
  }

  // ---- A league ------------------------------------------------------------

  function league(root) {
    const token = root.dataset.token;
    const signedIn = root.dataset.signedIn === 'true';
    const owner = root.dataset.owner === 'true';
    const open = root.dataset.open === 'true';
    const full = root.dataset.full === 'true';
    const people = Number(root.dataset.people) || 0;
    const path = `/predictions/${token}`;
    const form = root.querySelector('[data-ci-form]');
    const formTitle = root.querySelector('[data-ci-form-title]');
    const cancel = root.querySelector('[data-ci-cancel]');
    const formStatus = root.querySelector('[data-ci-form-status]');
    const you = root.querySelector('[data-ci-you]');
    const youName = root.querySelector('[data-ci-you-name]');
    const cta = root.querySelector('[data-ci-cta]');
    const gate = root.querySelector('[data-ci-gate]');
    const body = root.querySelector('[data-ci-board-body]');
    const shareStatus = root.querySelector('[data-ci-share-status]');
    const ownerBox = root.querySelector('[data-ci-owner]');
    const picture = root.querySelector('[data-ci-picture]');
    let editing = null;
    let answered = root.dataset.answered === 'true';
    const leagueEntry = readList(LEAGUES_KEY).find(item => item.token === token);
    const leagueKey = leagueEntry ? leagueEntry.key : null;
    const ballotEntry = readList(BALLOTS_KEY).find(item => item.token === token);
    const isOwner = owner || Boolean(leagueKey);

    const ballot = form ? ballotForm(form) : null;

    function showPicture(id) {
      if (!picture || !Number.isInteger(id)) return;
      picture.href = `${path}/calls/${id}.jpg?download=1`;
      picture.hidden = false;
    }

    if (!signedIn && ballotEntry) {
      answered = true;
      if (youName) youName.textContent = ballotEntry.name || '';
      showPicture(ballotEntry.id);
    }
    if (isOwner && ownerBox) ownerBox.hidden = false;

    function peeked() {
      try { return sessionStorage.getItem(PEEK_KEY) === token; } catch (error) { return false; }
    }

    function layout() {
      if (form) form.hidden = !open || (answered && !editing) || (full && !answered);
      if (you) you.hidden = !answered || Boolean(editing);
      if (cta) cta.hidden = signedIn || !answered;
      const gated = !answered && !isOwner && people > 0 && !peeked();
      if (gate) gate.hidden = !gated;
      if (body) body.hidden = gated;
    }
    layout();

    // Joining a second league: start from the calls this browser made last time.
    if (ballot && !answered) {
      const last = readLast();
      if (last) ballot.fill(last.picks, last.wildcard, signedIn ? '' : last.name);
      else if (signedIn) {
        send('GET', '/api/predictions/mine').then(data => {
          if (data && data.latest && !Object.keys(ballot.picks).length) ballot.fill(data.latest.picks, data.latest.wildcard || '');
        }).catch(() => { /* empty form is fine */ });
      }
    }

    // A guest's calls are only remembered in this browser; if they were taken out, offer the form again.
    if (!signedIn && ballotEntry) {
      send('POST', `/api/predictions/${token}/me`, { key: ballotEntry.key, ballot_id: ballotEntry.id })
        .then(data => {
          if (data && data.mine) {
            if (youName) youName.textContent = data.mine.name || '';
            return;
          }
          forget(BALLOTS_KEY, item => item.token === token);
          answered = false;
          if (picture) picture.hidden = true;
          layout();
        })
        .catch(() => { /* offline or rate limited: keep what the browser remembers */ });
    }

    const peek = root.querySelector('[data-ci-peek]');
    if (peek) peek.addEventListener('click', () => {
      try { sessionStorage.setItem(PEEK_KEY, token); } catch (error) { /* this view only */ }
      report('predictions_peeked');
      gate.hidden = true;
      body.hidden = false;
    });

    if (form) form.addEventListener('submit', async event => {
      event.preventDefault();
      if (ballot.submit.disabled) return;
      ballot.submit.disabled = true;
      say(formStatus, 'Saving your calls…');
      const payload = ballot.payload();
      if (editing && editing.key) {
        payload.key = editing.key;
        payload.ballot_id = editing.id;
      }
      try {
        const saved = await send('POST', `/api/predictions/${token}/ballots`, payload);
        const key = saved.key || (editing && editing.key);
        if (key) remember(BALLOTS_KEY, { token, id: saved.id, key, name: saved.name, league: document.title.split(' · ')[0], at: Date.now() });
        ballot.rememberLast();
        window.location.hash = 'board';
        window.location.reload();
      } catch (error) {
        say(formStatus, error.message, true);
        ballot.ready();
      }
    });

    async function loadMine() {
      const entry = readList(BALLOTS_KEY).find(item => item.token === token);
      const data = await send('POST', `/api/predictions/${token}/me`, entry ? { key: entry.key, ballot_id: entry.id } : {});
      return { mine: data.mine, entry };
    }

    const edit = root.querySelector('[data-ci-edit]');
    if (edit) edit.addEventListener('click', async () => {
      try {
        const { mine, entry } = await loadMine();
        if (!mine) {
          say(formStatus, 'Your calls couldn\'t be found from this browser.', true);
          return;
        }
        editing = { id: mine.id, key: entry ? entry.key : null };
        const person = form.querySelector('[data-ci-person]');
        person.value = mine.name;
        ballot.fill(mine.picks || {}, mine.wildcard || '', '', true);
        formTitle.textContent = 'Change your calls';
        cancel.hidden = false;
        layout();
        form.scrollIntoView({ block: 'start' });
      } catch (error) {
        say(formStatus, error.message, true);
      }
    });
    if (cancel) cancel.addEventListener('click', () => {
      editing = null;
      ballot.fill({}, '', '', false);
      cancel.hidden = true;
      formTitle.textContent = 'Make your calls to play';
      layout();
    });

    const takeBack = root.querySelector('[data-ci-takeback]');
    if (takeBack) takeBack.addEventListener('click', async () => {
      if (takeBack.dataset.armed !== 'true') {
        takeBack.dataset.armed = 'true';
        takeBack.textContent = 'Press again to take your calls out';
        return;
      }
      try {
        const { mine, entry } = await loadMine();
        if (!mine) throw new Error('Your calls couldn\'t be found from this browser.');
        await send('DELETE', `/api/predictions/${token}/ballots/${mine.id}`, entry ? { key: entry.key } : {});
        forget(BALLOTS_KEY, item => item.token === token);
        window.location.reload();
      } catch (error) {
        takeBack.textContent = error.message;
      }
    });

    const keep = root.querySelector('[data-ci-keep]');
    if (keep) keep.addEventListener('click', async () => {
      keep.disabled = true;
      try {
        const result = await send('POST', `/api/predictions/${token}/keep`);
        const added = result.added.length;
        keep.textContent = added ? `Added ${added} to your list` : 'Already on your list';
      } catch (error) {
        keep.textContent = error.message;
        keep.disabled = false;
      }
    });

    const signup = root.querySelector('[data-ci-signup]');
    if (signup) signup.addEventListener('click', () => report('predictions_signup_clicked'));
    if (picture) picture.addEventListener('click', () => report('predictions_saved'));

    const url = `${window.location.origin}${path}`;
    root.querySelectorAll('[data-ci-copy]').forEach(copy => copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(url);
        copy.textContent = 'Link copied';
        say(shareStatus, 'Link copied. Send it to whoever you want to beat.');
      } catch (error) {
        say(shareStatus, url);
      }
      report('predictions_shared');
    }));
    const share = root.querySelector('[data-ci-share]');
    if (share && typeof navigator.share === 'function') {
      share.hidden = false;
      share.addEventListener('click', async () => {
        try {
          await navigator.share({ title: document.title, text: 'I made my calls for the year. Make yours and we\'ll see who\'s right:', url });
          report('predictions_shared');
        } catch (error) { /* closed the sheet */ }
      });
    }

    root.querySelectorAll('[data-ci-remove]').forEach(button => {
      button.hidden = !isOwner;
      button.addEventListener('click', async () => {
        if (button.dataset.armed !== 'true') {
          button.dataset.armed = 'true';
          button.textContent = 'Remove?';
          return;
        }
        try {
          await send('DELETE', `/api/predictions/${token}/ballots/${button.dataset.ciRemove}`, { league_key: leagueKey });
          window.location.reload();
        } catch (error) {
          button.textContent = '!';
          button.title = error.message;
        }
      });
    });
    const remove = root.querySelector('[data-ci-delete]');
    if (remove) remove.addEventListener('click', async () => {
      if (remove.dataset.armed !== 'true') {
        remove.dataset.armed = 'true';
        remove.textContent = 'Press again to delete it for everyone';
        return;
      }
      try {
        await send('DELETE', `/api/predictions/${token}`, { key: leagueKey });
        forget(LEAGUES_KEY, item => item.token === token);
        window.location.assign('/predictions');
      } catch (error) {
        remove.textContent = error.message;
      }
    });

    // Back from signing up: what this browser made moves into the account, then the page redraws as theirs.
    if (signedIn && (readList(LEAGUES_KEY).length || readList(BALLOTS_KEY).length)) {
      claimAll().then(moved => {
        if (moved && ((moved.leagues || []).includes(token) || (moved.ballots || []).some(item => item.token === token))) {
          window.location.reload();
        }
      });
    }
  }

  function init() {
    const hubRoot = document.getElementById('callIt');
    if (hubRoot) hub(hubRoot);
    const leagueRoot = document.getElementById('callItLeague');
    if (leagueRoot) league(leagueRoot);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
