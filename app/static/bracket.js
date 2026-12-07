// Brackets (/bracket, /bracket/b/<token>, /bracket/<slug>): the maker, voting, and the keys a browser
// needs to close rounds on a bracket it made without an account (signing up claims them).
// The bracket pages are drawn by the server; this file sends votes and updates the counts in place.
(function () {
  'use strict';

  const LINKS_KEY = 'omnitrackr_brackets';
  const TOKEN = /^[A-Za-z0-9_-]{16,32}$/;
  const SIZES = [4, 8, 16];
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

  function readLinks() {
    try {
      const value = JSON.parse(localStorage.getItem(LINKS_KEY) || '[]');
      return Array.isArray(value)
        ? value.filter(item => item && TOKEN.test(item.token || '') && typeof item.key === 'string') : [];
    } catch (error) {
      return [];
    }
  }

  function writeLinks(list) {
    try {
      localStorage.setItem(LINKS_KEY, JSON.stringify(list.slice(-24)));
    } catch (error) { /* private mode */ }
  }

  function remember(entry) {
    writeLinks(readLinks().filter(item => item.token !== entry.token).concat([entry]));
  }

  function forget(token) {
    writeLinks(readLinks().filter(item => item.token !== token));
  }

  function keyFor(token) {
    const found = readLinks().find(item => item.token === token);
    return found ? found.key : null;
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
    node.classList.toggle('bk-status--bad', Boolean(bad));
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (error) {
      return false;
    }
  }

  function poster(entry, className) {
    const image = safeImage(entry.thumb || entry.image);
    if (image) {
      const img = el('img', className);
      img.src = image;
      img.alt = '';
      img.loading = 'lazy';
      img.decoding = 'async';
      img.referrerPolicy = 'no-referrer';
      return img;
    }
    return el('span', `${className} bk-thumb--text bk-kind--${entry.kind}`, (KINDS[entry.kind] || '?').slice(0, 1));
  }

  // ------------------------------------------------------------ the maker

  function maker(root) {
    const signedIn = root.dataset.signedIn === 'true';
    const seedsList = root.querySelector('[data-bk-seeds]');
    const nameInput = root.querySelector('[data-bk-name]');
    const makeButton = root.querySelector('[data-bk-make]');
    const status = root.querySelector('[data-bk-status]');
    const searchForm = root.querySelector('[data-bk-search]');
    const input = root.querySelector('#bkSearch');
    const results = root.querySelector('[data-bk-results]');
    const customForm = root.querySelector('[data-bk-custom]');
    const customLead = root.querySelector('[data-bk-custom-lead]');
    const customKind = root.querySelector('[data-bk-custom-kind]');
    let entrants = [];
    let size = 8;
    let source = '';
    let customText = '';
    let asked = 0;
    let timer = null;

    function sameAs(a, b) {
      return a.title.toLowerCase() === b.title.toLowerCase() && a.kind === b.kind && (a.year || 0) === (b.year || 0);
    }

    function draw() {
      seedsList.replaceChildren();
      for (let index = 0; index < size; index += 1) {
        const entry = entrants[index];
        const row = el('li', entry ? 'bk-seedrow' : 'bk-seedrow bk-seedrow--empty');
        row.append(el('span', 'bk-seedrow__num', String(index + 1)));
        if (!entry) {
          row.append(el('span', 'bk-seedrow__empty', 'Empty'));
          seedsList.append(row);
          continue;
        }
        row.append(poster(entry, 'bk-thumb'));
        const words = el('span', 'bk-seedrow__text');
        words.append(el('strong', '', entry.title));
        words.append(el('span', 'muted', [KINDS[entry.kind], entry.year].filter(Boolean).join(' · ')));
        row.append(words);
        const tools = el('span', 'bk-seedrow__tools');
        [['↑', -1, 'Move up'], ['↓', 1, 'Move down']].forEach(([mark, step, label]) => {
          const button = el('button', 'bk-icon', mark);
          button.type = 'button';
          button.setAttribute('aria-label', `${label}: ${entry.title}`);
          button.disabled = index + step < 0 || index + step >= entrants.length;
          button.addEventListener('click', () => {
            const other = index + step;
            [entrants[index], entrants[other]] = [entrants[other], entrants[index]];
            draw();
            const again = seedsList.children[other]?.querySelectorAll('.bk-icon')[step < 0 ? 0 : 1];
            if (again && !again.disabled) again.focus();
          });
          tools.append(button);
        });
        const remove = el('button', 'bk-icon', '×');
        remove.type = 'button';
        remove.setAttribute('aria-label', `Remove ${entry.title}`);
        remove.addEventListener('click', () => {
          entrants.splice(index, 1);
          draw();
        });
        tools.append(remove);
        row.append(tools);
        seedsList.append(row);
      }
      const missing = size - entrants.length;
      makeButton.disabled = missing !== 0;
      if (missing > 0) {
        say(status, `${missing} more to go.`);
      } else if (!status.classList.contains('bk-status--bad')) {
        say(status, 'Ready. Make the bracket to get the link.');
      }
    }

    function add(entry) {
      if (entrants.some(other => sameAs(other, entry))) {
        say(status, `${entry.title} is already in.`, true);
        return;
      }
      if (entrants.length >= size) {
        say(status, `All ${size} seeds are filled. Remove one, or pick a bigger bracket.`, true);
        return;
      }
      entrants.push(entry);
      report('bracket_started');
      say(status, '');
      draw();
    }

    function fill(items, label) {
      const picked = [];
      items.forEach(item => {
        if (picked.length >= size || !item || !item.title || !KINDS[item.kind]) return;
        const entry = {
          title: String(item.title).slice(0, 200), kind: item.kind,
          year: Number.isInteger(item.year) ? item.year : null, slug: item.slug || null,
          creator: item.creator || null, image: safeImage(item.image), thumb: safeImage(item.thumb || item.image),
        };
        if (!picked.some(other => sameAs(other, entry))) picked.push(entry);
      });
      if (picked.length < 4) {
        say(status, 'There aren\'t enough titles there for a bracket.', true);
        return;
      }
      if (picked.length < size) {
        size = SIZES.filter(value => value <= picked.length).pop();
        const radio = root.querySelector(`[data-bk-size][value="${size}"]`);
        if (radio) radio.checked = true;
      }
      entrants = picked.slice(0, size);
      if (label && !nameInput.value.trim()) nameInput.value = label.slice(0, 60);
      report('bracket_started');
      say(status, '');
      draw();
      say(status, `Filled with ${entrants.length}. Reorder them, swap some out, or press Shuffle.`);
    }

    root.querySelectorAll('[data-bk-size]').forEach(radio => {
      radio.addEventListener('change', () => {
        size = Number(radio.value);
        if (entrants.length > size) {
          entrants = entrants.slice(0, size);
          say(status, `Kept the first ${size}.`);
        }
        draw();
      });
    });

    root.querySelector('[data-bk-shuffle]')?.addEventListener('click', () => {
      for (let index = entrants.length - 1; index > 0; index -= 1) {
        const other = Math.floor(Math.random() * (index + 1));
        [entrants[index], entrants[other]] = [entrants[other], entrants[index]];
      }
      draw();
    });
    root.querySelector('[data-bk-clear]')?.addEventListener('click', () => {
      entrants = [];
      source = '';
      draw();
    });

    root.querySelectorAll('[data-bk-starter]').forEach(button => {
      button.addEventListener('click', async () => {
        try {
          const data = await send('GET', `/api/tier-list/templates?key=${encodeURIComponent(button.dataset.bkStarter)}`);
          const found = (data.templates || [])[0];
          if (!found) throw new Error('That set isn\'t available right now.');
          fill(found.items || [], `The best of ${found.name}`);
        } catch (error) {
          say(status, error.message, true);
        }
      });
    });
    root.querySelectorAll('[data-bk-library]').forEach(button => {
      button.addEventListener('click', async () => {
        try {
          const data = await send('GET', `/api/tier-list/library?kind=${encodeURIComponent(button.dataset.bkLibrary)}`);
          fill(data.items || [], `My ${button.textContent.replace(/^Your /, '')}, head to head`);
        } catch (error) {
          say(status, error.message, true);
        }
      });
    });

    function hideResults() {
      results.replaceChildren();
      customForm.hidden = true;
    }

    async function search() {
      const text = input.value.trim();
      const mine = ++asked;
      if (text.length < 2) {
        hideResults();
        return;
      }
      let rows = [];
      try {
        rows = (await send('GET', `/api/top-nine/search?q=${encodeURIComponent(text)}`)).results || [];
      } catch (error) {
        rows = [];
      }
      if (mine !== asked) return;
      results.replaceChildren();
      rows.slice(0, 6).forEach(row => {
        const button = el('button', 'bk-result');
        button.type = 'button';
        button.append(poster({ ...row, thumb: row.thumb }, 'bk-thumb'));
        const words = el('span', 'bk-result__text');
        words.append(el('strong', '', row.title));
        words.append(el('span', 'muted', [row.label, row.creator, row.year].filter(Boolean).join(' · ')));
        button.append(words);
        button.addEventListener('click', () => {
          add({ title: row.title, kind: row.kind, year: row.year, slug: row.slug, creator: row.creator,
            image: safeImage(row.image), thumb: safeImage(row.thumb) });
          input.value = '';
          hideResults();
          input.focus();
        });
        results.append(button);
      });
      customText = text.slice(0, 200);
      customLead.textContent = rows.length
        ? `Not there? Add "${customText}" as:` : `Nothing found. Add "${customText}" as:`;
      customForm.hidden = false;
    }

    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(search, 220);
    });
    searchForm.addEventListener('submit', event => {
      event.preventDefault();
      clearTimeout(timer);
      search();
    });
    customForm.addEventListener('submit', event => {
      event.preventDefault();
      if (!customText) return;
      add({ title: customText, kind: customKind.value, year: null, slug: null, creator: null, image: null });
      input.value = '';
      hideResults();
      input.focus();
    });

    makeButton.addEventListener('click', async () => {
      makeButton.disabled = true;
      say(status, 'Making your bracket…');
      const timerValue = root.querySelector('[data-bk-timer]:checked')?.value || '';
      try {
        const data = await send('POST', '/api/bracket', {
          name: nameInput.value.trim() || null,
          entrants: entrants.map(entry => ({ title: entry.title, kind: entry.kind, year: entry.year, slug: entry.slug,
            creator: entry.creator, image: entry.image })),
          round_hours: timerValue ? Number(timerValue) : null,
          source: source || null,
        });
        if (data.key) remember({ token: data.token, key: data.key, name: nameInput.value.trim() });
        if (!TOKEN.test(data.token || '')) throw new Error('That didn\'t work. Try again in a moment.');
        window.location.assign(`/bracket/b/${encodeURIComponent(data.token)}?made=1`);
      } catch (error) {
        makeButton.disabled = false;
        say(status, error.message, true);
      }
    });

    async function startFrom(ref) {
      try {
        const data = await send('GET', `/api/bracket/${encodeURIComponent(ref)}`);
        source = ref;
        size = SIZES.includes(data.size) ? data.size : 8;
        const radio = root.querySelector(`[data-bk-size][value="${size}"]`);
        if (radio) radio.checked = true;
        entrants = (data.entrants || []).slice(0, size).map(entry => ({
          title: entry.title, kind: entry.kind, year: entry.year, slug: entry.slug || null,
          creator: entry.creator || null, image: safeImage(entry.image), thumb: safeImage(entry.image),
        }));
        nameInput.value = (data.name || '').slice(0, 60);
        draw();
        say(status, 'Same titles, ready to reorder. Change the name if you like, then make it.');
      } catch (error) {
        draw();
        say(status, error.message, true);
      }
    }

    async function showMine() {
      const box = document.querySelector('[data-bk-mine]');
      const list = document.querySelector('[data-bk-mine-list]');
      if (!box || !list) return;
      let rows = [];
      if (signedIn) {
        const local = readLinks();
        if (local.length) {
          try {
            const claimed = await send('POST', '/api/bracket/claim', { links: local.map(({ token, key }) => ({ token, key })) });
            (claimed.claimed || []).forEach(forget);
          } catch (error) { /* try again next visit */ }
        }
        try {
          rows = (await send('GET', '/api/bracket/mine')).brackets || [];
        } catch (error) {
          rows = [];
        }
      } else {
        rows = readLinks().map(item => ({ token: item.token, name: item.name || 'Your bracket' }));
      }
      list.replaceChildren();
      rows.filter(row => TOKEN.test(row.token || '')).forEach(row => {
        const item = el('li', 'bk-mine__item');
        const link = el('a', '', row.name || 'Your bracket');
        // Built from a checked token only, so nothing stored in the browser can become a link elsewhere.
        link.href = `/bracket/b/${encodeURIComponent(row.token)}`;
        item.append(link);
        const note = row.champion ? `Won by ${row.champion}` : (row.round_name || (row.size ? `${row.size} titles` : ''));
        if (note) item.append(el('span', 'muted', note));
        list.append(item);
      });
      box.hidden = list.children.length === 0;
    }

    if (root.dataset.from) {
      startFrom(root.dataset.from);
    } else {
      draw();
      say(status, 'Search for titles or start from a set.');
    }
    showMine();
  }

  // ------------------------------------------------------------ a bracket page

  function setBars(scope) {
    scope.querySelectorAll('[data-bk-bar]').forEach(bar => {
      const share = Math.max(0, Math.min(100, Number(bar.dataset.share) || 0));
      bar.style.width = `${share}%`;
    });
  }

  function tally(side, count, total) {
    let box = side.querySelector('[data-bk-tally]');
    if (!box) {
      box = el('span', 'bk-side__tally');
      box.dataset.bkTally = '';
      const track = el('span', 'bk-side__bar');
      const fillBar = el('i');
      fillBar.dataset.bkBar = '';
      track.append(fillBar);
      box.append(track, el('span'));
      box.lastChild.dataset.bkCount = '';
      side.querySelector('.bk-side__meta').after(box);
    }
    const share = total ? Math.round((100 * count) / total) : 0;
    box.querySelector('[data-bk-bar]').dataset.share = String(share);
    box.querySelector('[data-bk-count]').textContent = `${share}% · ${count} vote${count === 1 ? '' : 's'}`;
  }

  // Titles with no cover yet: ask the site's cover lookup (cached for everyone after the first ask).
  async function lookCovers(scope) {
    const wanted = new Map();
    scope.querySelectorAll('[data-bk-look]').forEach(node => {
      const id = `${node.dataset.kind}|${node.dataset.title}|${node.dataset.year || ''}`;
      if (!wanted.has(id)) wanted.set(id, []);
      wanted.get(id).push(node);
    });
    for (const [id, nodes] of Array.from(wanted).slice(0, 16)) {
      const [kind, title, year] = id.split('|');
      try {
        const params = new URLSearchParams({ kind, title });
        if (year) params.set('year', year);
        const data = await send('GET', `/api/top-nine/art?${params}`);
        const image = safeImage(data.thumb || data.image);
        if (!image) continue;
        nodes.forEach(node => {
          const img = el('img');
          img.src = image;
          img.alt = '';
          img.decoding = 'async';
          img.referrerPolicy = 'no-referrer';
          node.replaceWith(img);
        });
      } catch (error) {
        if (error.status === 429) return;
      }
    }
  }

  function bracketPage(root) {
    const ref = root.dataset.ref;
    const path = root.dataset.path;
    const round = Number(root.dataset.round);
    const status = root.querySelector('[data-bk-status]');
    const progress = root.querySelector('[data-bk-progress]');
    const hint = root.querySelector('[data-bk-hint]');
    const key = TOKEN.test(ref) ? keyFor(ref) : null;
    const owner = root.querySelector('[data-bk-owner]');
    if (owner && key) {
      owner.hidden = false;
      root.dataset.owner = 'true';
    }
    setBars(root);
    lookCovers(root);
    const url = `${window.location.origin}${path}`;

    const openRound = root.querySelector(`.bk-vote [data-bk-round="${round}"]`);
    const matches = openRound ? Array.from(openRound.querySelectorAll('[data-bk-match]')) : [];
    let busy = false;

    function voted() {
      return matches.filter(match => match.dataset.voted !== undefined).length;
    }

    matches.forEach(match => {
      match.querySelectorAll('[data-bk-pick]').forEach(button => {
        button.addEventListener('click', async () => {
          if (busy) return;
          busy = true;
          const pick = Number(button.dataset.bkPick);
          try {
            const data = await send('POST', `/api/bracket/${encodeURIComponent(ref)}/vote`,
              { round, match: Number(match.dataset.bkMatch), pick });
            match.dataset.voted = String(pick);
            const votes = data.votes || [0, 0];
            match.querySelectorAll('[data-bk-pick]').forEach(side => {
              const mine = Number(side.dataset.bkPick) === pick;
              side.classList.toggle('is-mine', mine);
              side.setAttribute('aria-pressed', mine ? 'true' : 'false');
              tally(side, votes[Number(side.dataset.bkPick)] || 0, (votes[0] || 0) + (votes[1] || 0));
            });
            setBars(match);
            const done = voted();
            if (progress) progress.textContent = `${done} of ${matches.length} voted`;
            if (done === matches.length) {
              if (hint) hint.textContent = 'You\'ve voted on every matchup in this round. Send the link to whoever hasn\'t.';
              say(status, 'All in. Your votes count until the round closes.');
            } else {
              say(status, '');
              const next = matches.find(other => other.dataset.voted === undefined);
              if (next && match.dataset.voted !== undefined && document.activeElement === button) {
                next.scrollIntoView({ behavior: 'smooth', block: 'center' });
              }
            }
          } catch (error) {
            say(status, error.message, true);
          } finally {
            busy = false;
          }
        });
      });
    });

    const copy = root.querySelector('[data-bk-copy]');
    copy?.addEventListener('click', async () => {
      const ok = await copyText(url);
      copy.textContent = ok ? 'Copied' : url;
      report('bracket_shared');
      setTimeout(() => { copy.textContent = 'Copy link'; }, 2400);
    });
    const shareButton = root.querySelector('[data-bk-share]');
    if (shareButton && typeof navigator.share === 'function') {
      shareButton.hidden = false;
      shareButton.addEventListener('click', async () => {
        try {
          await navigator.share({ title: document.querySelector('h1')?.textContent || 'A bracket', url });
          report('bracket_shared');
        } catch (error) { /* closed the sheet */ }
      });
    }
    root.querySelector('[data-bk-save]')?.addEventListener('click', () => report('bracket_saved'));
    root.querySelectorAll('[data-bk-remix]').forEach(link => link.addEventListener('click', () => report('bracket_remix_clicked')));
    root.querySelectorAll('[data-bk-signup]').forEach(link => link.addEventListener('click', () => report('bracket_signup_clicked')));

    const close = root.querySelector('[data-bk-close]');
    close?.addEventListener('click', async () => {
      if (close.dataset.armed !== 'true') {
        close.dataset.armed = 'true';
        close.dataset.label = close.textContent;
        close.textContent = 'Press again to close it';
        setTimeout(() => {
          close.dataset.armed = 'false';
          close.textContent = close.dataset.label;
        }, 5000);
        return;
      }
      close.disabled = true;
      try {
        await send('POST', `/api/bracket/${encodeURIComponent(ref)}/close`, { round: Number(close.dataset.bkClose), key });
        window.location.reload();
      } catch (error) {
        close.disabled = false;
        say(status, error.message, true);
        if (owner) owner.append(el('p', 'bk-status bk-status--bad', error.message));
      }
    });

    const remove = root.querySelector('[data-bk-delete]');
    remove?.addEventListener('click', async () => {
      if (remove.dataset.armed !== 'true') {
        remove.dataset.armed = 'true';
        remove.textContent = 'Press again to delete it for everyone';
        return;
      }
      try {
        await send('DELETE', `/api/bracket/${encodeURIComponent(ref)}`, { key });
        forget(ref);
        window.location.assign('/bracket');
      } catch (error) {
        remove.textContent = error.message;
      }
    });

    if (new URLSearchParams(window.location.search).get('made') === '1') {
      const share = root.querySelector('.bk-share');
      if (share) {
        share.classList.add('bk-share--new');
        share.querySelector('h2').textContent = 'Your bracket is ready. Send the link';
        share.scrollIntoView({ block: 'center' });
      }
      try {
        window.history.replaceState(null, '', path);
      } catch (error) { /* fine */ }
    }
  }

  function start() {
    const makerRoot = document.getElementById('bracketMaker');
    if (makerRoot) maker(makerRoot);
    const page = document.getElementById('bracketPage');
    if (page) bracketPage(page);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
}());
