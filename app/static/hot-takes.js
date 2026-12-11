// Hot takes (/hot-takes): vote on a set of takes, or write your own and get a link.
// A set's split stays hidden until you answer that take (the server only sends it then).
// The writer keeps its draft in this browser; the server stores a set once "Get my link"
// is pressed (POST /api/hot-takes), and later changes update it (PUT).
(function () {
  'use strict';

  const DRAFT_KEY = 'omnitrackr_hot_takes_draft';
  const LINKS_KEY = 'omnitrackr_hot_takes_links';
  const TOKEN = /^[A-Za-z0-9_-]{16,32}$/;
  const MAX_TEXT = 160;
  const LABELS = { agree: 'Agree', disagree: 'No way', unseen: "Haven't seen it" };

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

  function readJSON(key, fallback) {
    try {
      const value = JSON.parse(localStorage.getItem(key) || 'null');
      return value === null ? fallback : value;
    } catch (error) {
      return fallback;
    }
  }

  function writeJSON(key, value) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (error) {
      return false;
    }
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function links() {
    const list = readJSON(LINKS_KEY, []);
    return Array.isArray(list) ? list.filter((item) => item && TOKEN.test(item.token || '') && typeof item.key === 'string') : [];
  }

  function remember(token, key, name) {
    const list = links().filter((item) => item.token !== token);
    list.unshift({ token, key, name: String(name || '').slice(0, 40), at: Date.now() });
    writeJSON(LINKS_KEY, list.slice(0, 12));
  }

  function forget(tokens) {
    const drop = new Set(tokens);
    writeJSON(LINKS_KEY, links().filter((item) => !drop.has(item.token)));
  }

  function keyFor(token) {
    const found = links().find((item) => item.token === token);
    return found ? found.key : null;
  }

  async function send(url, method, body) {
    const response = await fetch(url, {
      method, credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = {};
    try { data = await response.json(); } catch (error) { data = {}; }
    if (!response.ok) {
      const message = typeof data.detail === 'string' ? data.detail : 'Something went wrong. Try again in a moment.';
      throw new Error(message);
    }
    return data;
  }

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (error) {
      return false;
    }
  }

  function canShare() {
    return typeof navigator.share === 'function';
  }

  // ------------------------------------------------------------ results

  function heatBadge(heat) {
    if (!heat) {
      return el('span', 'ht-heat ht-heat--none', 'Too soon to tell');
    }
    const badge = el('span', `ht-heat ht-heat--${heat.level}`);
    badge.append(el('strong', '', heat.label), document.createTextNode(` ${heat.degrees}°`));
    return badge;
  }

  function renderResult(item, split, mine, owner) {
    const box = item.querySelector('[data-ht-result]');
    if (!box || !split) return;
    box.replaceChildren();
    const bar = el('div', 'ht-split');
    bar.setAttribute('aria-hidden', 'true');
    const agree = el('span', 'ht-split__agree');
    const disagree = el('span', 'ht-split__disagree');
    if (split.answered) {
      agree.style.width = `${split.agree_pct}%`;
      disagree.style.width = `${split.disagree_pct}%`;
    } else {
      bar.classList.add('ht-split--empty');
    }
    bar.append(agree, disagree);
    const line = el('p', 'ht-split__line');
    if (split.answered) {
      line.append(
        el('span', 'ht-split__a', `${split.agree_pct}% agree`),
        el('span', 'ht-split__d', `${split.disagree_pct}% no way`),
      );
    } else {
      line.append(el('span', 'ht-split__a', 'No answers with an opinion yet'));
    }
    const meta = el('p', 'ht-split__meta');
    const people = split.answered === 1 ? '1 answer' : `${split.answered.toLocaleString()} answers`;
    meta.append(heatBadge(split.heat), document.createTextNode(` ${people}`));
    if (split.unseen) meta.append(document.createTextNode(` · ${split.unseen.toLocaleString()} haven't seen it`));
    if (!split.heat && split.answered < 3) {
      meta.append(document.createTextNode(` · a temperature after ${3 - split.answered} more`));
    }
    box.append(bar, line, meta);
    if (mine && !owner) {
      const you = el('p', 'ht-split__you', `You said ${LABELS[mine]}.`);
      box.append(you);
    }
    box.hidden = false;
    item.classList.add('is-answered');
  }

  function renderSummary(set, summary, data) {
    const box = set.querySelector('[data-ht-summary]');
    if (!box || !summary) return;
    box.replaceChildren();
    if (summary.degrees === null || summary.degrees === undefined) {
      box.append(el('p', 'ht-summary__lead', 'Not enough answers for a temperature yet.'),
        el('p', 'muted', 'Each take needs three people who answered Agree or No way. Send the link to a few more.'));
    } else {
      const head = el('p', 'ht-summary__lead');
      head.append(document.createTextNode('This set runs '), heatBadge({ label: summary.label, degrees: summary.degrees,
        level: Math.min(5, Math.floor(summary.degrees / 20) + 1) }));
      box.append(head);
      if (summary.hottest) {
        box.append(el('p', 'ht-summary__hot', `Hottest: “${summary.hottest.text}” (${summary.hottest.degrees}% said no way)`));
      }
    }
    if (data && data.agreed !== undefined && !data.owner) {
      box.append(el('p', 'ht-summary__you', data.agreed === 1 ? 'You agreed with 1 take.' :
        `You agreed with ${data.agreed} of ${data.count} takes.`));
    }
    box.hidden = false;
  }

  function setUpSet(set) {
    const token = set.dataset.token;
    if (!TOKEN.test(token || '')) return;
    const status = set.querySelector('[data-ht-status]');
    const house = set.id === 'htHouse';
    const count = Number(set.dataset.count) || 0;
    const answers = {};
    let owner = set.dataset.owner === 'true';
    let busy = false;

    function say(text) { if (status) status.textContent = text || ''; }

    function agreedCount() {
      return Object.values(answers).filter((value) => value === 'agree').length;
    }

    function mark(item, value) {
      item.querySelectorAll('[data-ht-vote]').forEach((button) => {
        button.setAttribute('aria-pressed', button.dataset.htVote === value ? 'true' : 'false');
      });
    }

    function finished(summary) {
      renderSummary(set, summary, { agreed: agreedCount(), count, owner });
      const after = set.querySelector('[data-ht-after]');
      if (after) after.hidden = false;
    }

    function apply(data) {
      owner = Boolean(data.owner);
      set.classList.toggle('is-owner', owner);
      const ownerBox = set.querySelector('[data-ht-owner]');
      if (ownerBox) ownerBox.hidden = !owner;
      (data.takes || []).forEach((take) => {
        const item = set.querySelector(`[data-ht-take="${CSS.escape(take.id)}"]`);
        if (!item) return;
        if (take.mine) {
          answers[take.id] = take.mine;
          mark(item, take.mine);
        }
        if (owner) item.querySelector('[data-ht-buttons]')?.setAttribute('hidden', '');
        if (take.split) renderResult(item, take.split, take.mine, owner);
      });
      if (data.summary) finished(data.summary);
    }

    send(`/api/hot-takes/${token}`, 'GET').then(apply).catch(() => {});

    set.addEventListener('click', async (event) => {
      const button = event.target.closest('[data-ht-vote]');
      if (!button || owner || busy) return;
      const item = button.closest('[data-ht-take]');
      if (!item) return;
      const value = button.dataset.htVote;
      const takeId = item.dataset.htTake;
      busy = true;
      mark(item, value);
      say('');
      try {
        const data = await send(`/api/hot-takes/${token}/vote`, 'POST', { take: takeId, vote: value });
        answers[takeId] = value;
        renderResult(item, data, value, false);
        if (data.summary) {
          finished(data.summary);
          report('hot_takes_finished');
          const next = set.querySelector('[data-ht-summary]');
          if (next && !set.dataset.summaryShown) {
            set.dataset.summaryShown = '1';
            next.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          }
        } else {
          const nextItem = [...set.querySelectorAll('[data-ht-take]')].find((node) => !answers[node.dataset.htTake]);
          if (nextItem && window.matchMedia('(max-width: 720px)').matches) {
            nextItem.scrollIntoView({ behavior: 'smooth', block: 'center' });
          }
        }
      } catch (error) {
        mark(item, answers[takeId] || '');
        say(error.message);
      } finally {
        busy = false;
      }
    });

    const copyButton = set.querySelector('[data-ht-copy-page]');
    const shareButton = set.querySelector('[data-ht-share-page]');
    const url = `${location.origin}/hot-takes/${token}`;
    copyButton?.addEventListener('click', async () => {
      say(await copy(url) ? 'Link copied.' : url);
    });
    if (shareButton && canShare()) {
      shareButton.hidden = false;
      shareButton.addEventListener('click', () => {
        navigator.share({ title: document.title, text: 'Agree or disagree?', url }).catch(() => {});
      });
    }
    set.querySelectorAll('[data-ht-remix]').forEach((link) => link.addEventListener('click', () => report('hot_takes_remix_clicked')));

    set.querySelector('[data-ht-delete]')?.addEventListener('click', async (event) => {
      const button = event.currentTarget;
      if (button.dataset.confirm !== '1') {
        button.dataset.confirm = '1';
        button.textContent = 'Press again to delete';
        return;
      }
      try {
        await send(`/api/hot-takes/${token}`, 'DELETE', { key: keyFor(token) });
        forget([token]);
        location.href = '/hot-takes';
      } catch (error) {
        say(error.message);
      }
    });
    set.querySelectorAll('[data-ht-owner-save]').forEach((link) => link.addEventListener('click', () => report('hot_takes_saved')));
  }

  // ------------------------------------------------------------ the writer

  function setUpWriter(tool) {
    const list = tool.querySelector('[data-ht-list]');
    const nameInput = tool.querySelector('[data-ht-name]');
    const addButton = tool.querySelector('[data-ht-add]');
    const makeButton = tool.querySelector('[data-ht-make]');
    const hint = tool.querySelector('[data-ht-hint]');
    const ready = tool.querySelector('[data-ht-ready]');
    const status = tool.querySelector('[data-ht-make-status]');
    const min = Number(tool.dataset.min) || 3;
    const max = Number(tool.dataset.max) || 7;
    const signedIn = tool.dataset.signedIn === 'true';
    const source = TOKEN.test(tool.dataset.from || '') ? tool.dataset.from : '';
    let state = { token: null, key: null, version: null };
    let lastFocused = null;
    let started = false;

    function say(text) { if (status) status.textContent = text || ''; }

    function inputs() { return [...list.querySelectorAll('[data-ht-input]')]; }

    function theme() {
      const picked = tool.querySelector('[data-ht-theme]:checked');
      return picked ? picked.value : 'ember';
    }

    function addRow(text) {
      const index = inputs().length;
      if (index >= max) return null;
      const row = el('li', 'ht-write__row');
      const label = el('label', 'sr-only', `Take ${index + 1}`);
      label.htmlFor = `htTake${index}`;
      const num = el('span', 'ht-write__num', String(index + 1));
      num.setAttribute('aria-hidden', 'true');
      const area = document.createElement('textarea');
      area.id = `htTake${index}`;
      area.rows = 2;
      area.maxLength = MAX_TEXT;
      area.dataset.htInput = '';
      area.placeholder = 'Say something people will argue with';
      area.value = text || '';
      const counter = el('span', 'ht-write__count');
      counter.dataset.htCount = '';
      counter.setAttribute('aria-hidden', 'true');
      row.append(label, num, area, counter);
      list.append(row);
      return area;
    }

    function takes() {
      return inputs().map((area) => area.value.replace(/\s+/g, ' ').trim()).filter(Boolean);
    }

    function refresh() {
      const written = takes();
      const blanks = written.filter((text) => text.includes('___')).length;
      const ok = written.length - blanks >= min;
      makeButton.disabled = !ok;
      if (blanks) hint.textContent = 'Fill in the blanks (___) with a title first.';
      else if (written.length < min) hint.textContent = `Write ${min - written.length} more ${min - written.length === 1 ? 'take' : 'takes'}.`;
      else hint.textContent = state.token ? 'Changes update your link. A take you reword starts again with no votes.' :
        `${written.length} takes. You can add up to ${max}.`;
      addButton.hidden = inputs().length >= max;
      inputs().forEach((area) => {
        const counter = area.parentElement.querySelector('[data-ht-count]');
        if (counter) counter.textContent = area.value.length > MAX_TEXT - 40 ? `${MAX_TEXT - area.value.length}` : '';
      });
      writeJSON(DRAFT_KEY, { name: nameInput.value, theme: theme(), takes: inputs().map((area) => area.value),
        token: state.token, version: state.version });
    }

    function fill(data) {
      nameInput.value = data.name || '';
      const texts = Array.isArray(data.takes) ? data.takes.map((take) => (typeof take === 'string' ? take : take.text || '')) : [];
      list.replaceChildren();
      const rows = Math.max(min, Math.min(max, texts.length));
      for (let index = 0; index < rows; index += 1) addRow(texts[index] || '');
      const radio = tool.querySelector(`[data-ht-theme][value="${CSS.escape(data.theme || 'ember')}"]`);
      if (radio) radio.checked = true;
    }

    function showReady(reply) {
      const url = reply.url || `${location.origin}${reply.path}`;
      const version = reply.version || '';
      tool.querySelector('[data-ht-link-url]').value = url;
      const preview = tool.querySelector('[data-ht-preview]');
      preview.src = `${reply.path}/card.png?v=${encodeURIComponent(version)}-0`;
      tool.querySelector('[data-ht-save="story"]').href = `${reply.path}/story.jpg?download=1&v=${encodeURIComponent(version)}`;
      tool.querySelector('[data-ht-open]').href = reply.path;
      const note = tool.querySelector('[data-ht-note]');
      if (reply.expires_at) {
        const when = new Date(reply.expires_at);
        note.textContent = `Without an account this link works until ${when.toLocaleDateString(undefined, { month: 'long', day: 'numeric' })}.`;
      } else {
        note.textContent = 'You get a note when people vote. Open your page any time to see the splits.';
      }
      const cta = tool.querySelector('[data-ht-cta]');
      if (cta) cta.hidden = signedIn;
      ready.hidden = false;
      makeButton.textContent = 'Save changes';
    }

    async function make() {
      const body = { name: nameInput.value, theme: theme(), takes: takes().map((text) => ({ text })) };
      makeButton.disabled = true;
      say('');
      try {
        let reply;
        if (state.token) {
          reply = await send(`/api/hot-takes/${state.token}`, 'PUT', { ...body, key: state.key || keyFor(state.token) });
        } else {
          reply = await send('/api/hot-takes', 'POST', { ...body, source: source || null });
          if (reply.key) remember(reply.token, reply.key, reply.name);
        }
        state = { token: reply.token, key: reply.key || state.key, version: reply.version };
        showReady(reply);
        refresh();
        ready.scrollIntoView({ behavior: 'smooth', block: 'start' });
        if (signedIn) loadMine();
      } catch (error) {
        say(error.message);
      } finally {
        refresh();
      }
    }

    function clear() {
      state = { token: null, key: null, version: null };
      writeJSON(DRAFT_KEY, null);
      fill({ name: '', takes: [], theme: 'ember' });
      ready.hidden = true;
      makeButton.textContent = 'Get my link';
      if (history.replaceState) history.replaceState(null, '', '/hot-takes#write');
      refresh();
      inputs()[0]?.focus();
    }

    list.addEventListener('input', () => {
      if (!started) { started = true; report('hot_takes_started'); }
      refresh();
    });
    list.addEventListener('focusin', (event) => {
      if (event.target.matches('[data-ht-input]')) lastFocused = event.target;
    });
    nameInput.addEventListener('input', refresh);
    tool.querySelectorAll('[data-ht-theme]').forEach((radio) => radio.addEventListener('change', refresh));
    addButton.addEventListener('click', () => {
      const area = addRow('');
      refresh();
      area?.focus();
    });
    tool.querySelectorAll('[data-ht-starter]').forEach((chip) => chip.addEventListener('click', () => {
      const text = chip.dataset.htStarter || '';
      let target = lastFocused && !lastFocused.value.trim() ? lastFocused : inputs().find((area) => !area.value.trim());
      if (!target) target = addRow('');
      if (!target) { say(`That's ${max} takes already. Clear one to use a starter.`); return; }
      target.value = text;
      target.focus();
      const blank = text.indexOf('___');
      if (blank >= 0) target.setSelectionRange(blank, blank + 3);
      if (!started) { started = true; report('hot_takes_started'); }
      refresh();
    }));
    makeButton.addEventListener('click', make);
    tool.querySelector('[data-ht-clear]')?.addEventListener('click', clear);
    tool.querySelector('[data-ht-copy]')?.addEventListener('click', async () => {
      const url = tool.querySelector('[data-ht-link-url]').value;
      say(await copy(url) ? 'Link copied. Paste it in the group chat.' : url);
      report('hot_takes_shared');
    });
    const shareButton = tool.querySelector('[data-ht-share]');
    if (shareButton && canShare()) {
      shareButton.hidden = false;
      shareButton.addEventListener('click', () => {
        const url = tool.querySelector('[data-ht-link-url]').value;
        navigator.share({ title: nameInput.value || 'My hot takes', text: 'Agree or disagree?', url })
          .then(() => report('hot_takes_shared')).catch(() => {});
      });
    }
    tool.querySelector('[data-ht-save="story"]')?.addEventListener('click', () => report('hot_takes_saved'));
    tool.querySelectorAll('[data-ht-signup]').forEach((link) => link.addEventListener('click', () => report('hot_takes_signup_clicked')));

    async function loadMine() {
      const box = tool.querySelector('[data-ht-mine]');
      const target = tool.querySelector('[data-ht-mine-list]');
      if (!box || !target) return;
      try {
        const data = await send('/api/hot-takes/mine', 'GET');
        const sets = Array.isArray(data.sets) ? data.sets : [];
        target.replaceChildren();
        sets.forEach((item) => {
          const row = el('li', 'ht-mine__item');
          const link = el('a', 'ht-mine__name', item.name);
          link.href = item.path;
          const first = el('p', 'ht-mine__first', `“${item.first}”`);
          const meta = el('p', 'ht-mine__meta');
          const voters = item.voters === 1 ? '1 person voted' : `${item.voters} people voted`;
          meta.append(document.createTextNode(`${item.count} takes · ${voters} `));
          if (item.summary && item.summary.degrees !== null && item.summary.degrees !== undefined) {
            meta.append(heatBadge({ label: item.summary.label, degrees: item.summary.degrees,
              level: Math.min(5, Math.floor(item.summary.degrees / 20) + 1) }));
          }
          row.append(link, first, meta);
          target.append(row);
        });
        box.hidden = !sets.length;
      } catch (error) { /* the list is a bonus */ }
    }

    async function claim() {
      const mine = links();
      if (!mine.length) return;
      try {
        const data = await send('/api/hot-takes/claim', 'POST', { links: mine.map(({ token, key }) => ({ token, key })) });
        const claimed = Array.isArray(data.claimed) ? data.claimed : [];
        if (claimed.length) forget(claimed);
      } catch (error) { /* try again next visit */ }
    }

    async function start() {
      const edit = TOKEN.test(tool.dataset.edit || '') ? tool.dataset.edit : '';
      const draft = readJSON(DRAFT_KEY, null);
      if (edit) {
        try {
          const data = await send(`/api/hot-takes/${edit}`, 'GET');
          if (data.editable) {
            fill(data);
            state = { token: edit, key: keyFor(edit), version: data.version };
            showReady({ ...data, url: `${location.origin}${data.path}`, expires_at: null });
            refresh();
            return;
          }
          say('Only the person who wrote these takes can change them. You can write your own below.');
        } catch (error) {
          say(error.message);
        }
      }
      if (draft && typeof draft === 'object' && !source) {
        fill(draft);
        if (draft.token && TOKEN.test(draft.token)) {
          state = { token: draft.token, key: keyFor(draft.token), version: draft.version || null };
          if (!state.key && !signedIn) state = { token: null, key: null, version: null };
        }
      }
      refresh();
    }

    start();
    if (signedIn) claim().then(loadMine);
  }

  function boot() {
    document.querySelectorAll('[data-ht-set]').forEach(setUpSet);
    const tool = document.querySelector('.ht-tool');
    if (tool) setUpWriter(tool);
    document.querySelectorAll('.ht-cta--shared [data-ht-signup]').forEach((link) => link.addEventListener('click', () => report('hot_takes_signup_clicked')));
    document.querySelectorAll('.ht-cta--shared [data-ht-remix]').forEach((link) => link.addEventListener('click', () => report('hot_takes_remix_clicked')));
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
}());
