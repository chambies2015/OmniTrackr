// "How well do you know my taste?" (/know-me, /know-me/q/<token>). The pages are drawn on the server; this script
// plays the quiz from the JSON block, puts a finished score on the board, and runs the owner's buttons. Nothing
// from the server or a player is ever set as HTML.
(function () {
  'use strict';

  const LETTERS = ['A', 'B', 'C', 'D', 'E', 'F'];

  // The same lines the server writes for a finished score (app/know_me.py verdict).
  function verdict(right, total, name) {
    if (!total) return '';
    const share = right / total;
    if (right === total) return `Every one right. You might know ${name}'s taste better than ${name} does.`;
    if (share >= 0.8) return `Close to perfect. You and ${name} must swap recommendations a lot.`;
    if (share >= 0.6) return `Solid. You know the big things about ${name}'s taste.`;
    if (share >= 0.4) return `Not bad. ${name} has a few surprises on the shelf.`;
    return `${name} kept a few secrets from you. Time to ask what they've been watching.`;
  }

  function safeImage(url) {
    return typeof url === 'string' && /^https:\/\/[^\s"'<>]+$/.test(url) && url.length <= 1000 ? url : null;
  }

  function safeQuizPath(path) {
    return typeof path === 'string' && /^\/know-me\/q\/[A-Za-z0-9_-]{16,40}$/.test(path) ? path : '/know-me';
  }

  if (typeof module === 'object' && module.exports) {
    module.exports = { verdict, safeImage, safeQuizPath };
    return;
  }

  const reported = new Set();
  function report(event) {
    if (reported.has(event) || !navigator.sendBeacon) return;
    reported.add(event);
    try {
      navigator.sendBeacon('/api/funnel', new Blob([JSON.stringify({ event })], { type: 'application/json' }));
    } catch (error) { /* analytics only */ }
  }
  document.addEventListener('click', event => {
    if (event.target.closest && event.target.closest('[data-km-signup]')) report('know_me_signup_clicked');
  });

  async function api(path, options = {}) {
    const init = { method: options.method || 'GET', credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (options.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, init);
    if (response.status === 401 && options.member) {
      window.location.href = `/?next=${encodeURIComponent('/know-me')}#login`;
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

  function cover(url, alt, className) {
    const src = safeImage(url);
    if (!src) return null;
    const img = el('img', className);
    img.src = src;
    img.alt = alt || '';
    img.loading = 'lazy';
    img.decoding = 'async';
    img.referrerPolicy = 'no-referrer';
    return img;
  }

  // ---------------------------------------------------------------- the quiz

  function readData() {
    const block = document.getElementById('knowMeData');
    if (!block) return null;
    try {
      const data = JSON.parse(block.textContent || '{}');
      return data && Array.isArray(data.questions) ? data : null;
    } catch (error) { return null; }
  }

  function drawBoard(rows) {
    const section = document.getElementById('board');
    if (!section || !Array.isArray(rows)) return;
    const list = el('ol', 'km-board');
    list.dataset.kmBoard = '';
    rows.forEach(row => {
      const item = el('li', 'km-board__row');
      item.appendChild(el('span', 'km-board__place', Number(row.place) || ''));
      const name = el('span', 'km-board__name', row.name || 'Someone');
      if (row.member) name.appendChild(el('span', 'km-board__tag', 'member'));
      item.appendChild(name);
      const score = el('span', 'km-board__score', Number(row.score) || 0);
      score.appendChild(el('small', '', `/${Number(row.total) || 0}`));
      item.appendChild(score);
      if (row.mine) item.classList.add('km-board__row--mine');
      list.appendChild(item);
    });
    const old = section.querySelector('[data-km-board], [data-km-empty]');
    if (old) old.replaceWith(list); else section.appendChild(list);
  }

  function startQuiz(root, data) {
    const stage = root.querySelector('[data-km-stage]');
    const questions = data.questions;
    const state = { index: 0, right: 0, choices: [] };
    const name = String(data.name || 'them');

    function header(question) {
      const top = el('div', 'km-q__top');
      top.appendChild(el('span', 'km-q__count', `Question ${state.index + 1} of ${questions.length}`));
      if (question.format) top.appendChild(el('span', 'km-q__format', question.format));
      top.appendChild(el('span', 'km-q__score', `${state.right} right`));
      const bar = el('div', 'km-q__bar');
      const fill = el('span');
      fill.style.setProperty('--km-progress', String(state.index / questions.length));
      bar.appendChild(fill);
      const wrap = el('div');
      wrap.append(top, bar);
      return wrap;
    }

    async function answer(question, choice, buttons, after) {
      buttons.forEach(button => { button.disabled = true; });
      let result;
      try {
        if (data.mode === 'sample') {
          result = { correct: choice === question.answer, answer: question.answer, reveal: question.reveal || '' };
        } else {
          result = await api(`/api/know-me/q/${encodeURIComponent(data.token)}/check`, {
            method: 'POST', body: { index: state.index, choice } });
        }
      } catch (error) {
        buttons.forEach(button => { button.disabled = false; });
        say(after.querySelector('[data-km-say]'), error.message, 'error');
        return;
      }
      state.choices.push(choice);
      if (result.correct) state.right += 1;
      const tally = stage.querySelector('.km-q__score');
      if (tally) tally.textContent = `${state.right} right`;
      buttons.forEach((button, index) => {
        if (index === result.answer) button.classList.add('km-option--right');
        else if (index === choice) button.classList.add('km-option--wrong');
        button.setAttribute('aria-pressed', index === choice ? 'true' : 'false');
      });
      const line = el('p', `km-reveal ${result.correct ? 'km-reveal--right' : 'km-reveal--wrong'}`);
      line.appendChild(el('strong', '', result.correct ? 'Right. ' : 'Not quite. '));
      line.appendChild(document.createTextNode(String(result.reveal || '')));
      after.replaceChildren(line);
      const next = el('button', 'button km-next', state.index + 1 < questions.length ? 'Next question' : 'See my score');
      next.type = 'button';
      next.addEventListener('click', () => {
        state.index += 1;
        if (state.index < questions.length) showQuestion(); else showEnd();
      });
      after.appendChild(next);
      next.focus({ preventScroll: true });
    }

    function showQuestion() {
      const question = questions[state.index];
      const card = el('div', 'km-q');
      card.appendChild(header(question));
      const body = el('div', 'km-q__body');
      const art = question.image ? cover(question.image, '', 'km-q__art') : null;
      if (art) body.appendChild(art);
      const prompt = el('h3', 'km-q__prompt', question.prompt);
      prompt.tabIndex = -1;
      body.appendChild(prompt);
      card.appendChild(body);
      const options = el('div', `km-options${question.options.some(option => option.image) ? ' km-options--art' : ''}`);
      options.setAttribute('role', 'group');
      options.setAttribute('aria-label', 'Answers');
      const after = el('div', 'km-after');
      after.appendChild(el('p', 'km-status', ''));
      after.firstChild.dataset.kmSay = '';
      const buttons = question.options.map((option, index) => {
        const button = el('button', 'km-option');
        button.type = 'button';
        const pic = option.image ? cover(option.image, '', 'km-option__art') : null;
        if (pic) button.appendChild(pic);
        button.appendChild(el('span', 'km-option__letter', LETTERS[index] || ''));
        const text = el('span', 'km-option__text');
        text.appendChild(el('span', 'km-option__label', option.label));
        if (option.sub) text.appendChild(el('span', 'km-option__sub', option.sub));
        button.appendChild(text);
        button.addEventListener('click', () => answer(question, index, buttons, after));
        options.appendChild(button);
        return button;
      });
      card.append(options, after);
      stage.replaceChildren(card);
      prompt.focus({ preventScroll: true });
      if (state.index > 0) card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }

    function endCard() {
      const card = el('div', 'km-end');
      const big = el('p', 'km-end__score');
      big.appendChild(el('strong', '', state.right));
      big.appendChild(el('span', '', ` of ${questions.length}`));
      card.appendChild(big);
      card.appendChild(el('p', 'km-end__verdict', verdict(state.right, questions.length, name)));
      return card;
    }

    function ownLinks(card) {
      const row = el('div', 'km-row');
      const make = el('a', 'button', data.member ? 'Make my own quiz' : 'Make mine, free');
      make.href = data.member ? '/know-me' : `/?next=${encodeURIComponent('/know-me')}#signup`;
      if (!data.member) { make.rel = 'nofollow'; make.dataset.kmSignup = ''; }
      row.appendChild(make);
      const again = el('button', 'button button--ghost', 'Play again');
      again.type = 'button';
      again.addEventListener('click', () => { state.index = 0; state.right = 0; state.choices = []; showQuestion(); });
      if (data.mode === 'sample' || data.owner) row.appendChild(again);
      card.appendChild(row);
    }

    function showEnd() {
      const card = endCard();
      stage.replaceChildren(card);
      if (data.mode === 'sample') {
        report('know_me_sample_finished');
        card.appendChild(el('p', 'km-hint', 'Yours gets written from your own library. Send it to the people who think they know you.'));
        ownLinks(card);
        return;
      }
      if (data.owner) {
        card.appendChild(el('p', 'km-hint', "That's how it plays. Your own score doesn't go on the board."));
        ownLinks(card);
        return;
      }
      const status = el('p', 'km-status');
      status.setAttribute('role', 'status');
      status.setAttribute('aria-live', 'polite');
      async function submit(guestName, website) {
        say(status, 'Putting you on the board…');
        try {
          const result = await api(`/api/know-me/q/${encodeURIComponent(data.token)}/plays`, {
            method: 'POST', body: { choices: state.choices, name: guestName || null, website: website || null } });
          const done = endCard();
          done.querySelector('.km-end__verdict').textContent = String(result.verdict || '');
          const place = el('p', 'km-end__place');
          place.textContent = result.others
            ? `You're number ${Number(result.place)} on the board and beat ${Number(result.beat)} of ${Number(result.others)} other ${Number(result.others) === 1 ? 'player' : 'players'}.`
            : "You're the first on the board.";
          done.appendChild(place);
          ownLinks(done);
          stage.replaceChildren(done);
          drawBoard((result.board || []).map(row => ({ ...row, mine: row.id === result.id })));
        } catch (error) {
          say(status, error.message, 'error');
        }
      }
      if (data.member) {
        card.appendChild(status);
        submit();
        return;
      }
      const form = el('form', 'km-form km-board-form');
      form.noValidate = true;
      const label = el('label', '', 'Your name for the board');
      label.htmlFor = 'kmPlayerName';
      const input = el('input');
      input.id = 'kmPlayerName';
      input.type = 'text';
      input.maxLength = 40;
      input.autocomplete = 'given-name';
      input.required = true;
      const trap = el('input', 'km-trap');
      trap.type = 'text';
      trap.name = 'website';
      trap.tabIndex = -1;
      trap.autocomplete = 'off';
      trap.setAttribute('aria-hidden', 'true');
      const row = el('div', 'km-share__row');
      const go = el('button', 'button', 'Put me on the board');
      go.type = 'submit';
      row.append(input, go);
      form.append(label, row, trap, status);
      form.addEventListener('submit', event => {
        event.preventDefault();
        const value = input.value.trim();
        if (!value) { say(status, 'Add your name first.', 'error'); input.focus(); return; }
        go.disabled = true;
        submit(value, trap.value).finally(() => { go.disabled = false; });
      });
      card.appendChild(form);
      card.appendChild(el('p', 'km-hint', 'Only your name and score go on the board.'));
      ownLinks(card);
      input.focus({ preventScroll: true });
    }

    function showIntro() {
      const card = el('div', 'km-intro-card');
      if (data.played) {
        card.appendChild(el('p', 'km-end__score', ''));
        card.firstChild.append(el('strong', '', data.played.score), el('span', '', ` of ${data.played.total}`));
        card.appendChild(el('p', 'km-hint', "You've played this one. Your score is on the board below."));
        const row = el('div', 'km-row');
        const make = el('a', 'button', 'Make my own quiz');
        make.href = '/know-me';
        row.appendChild(make);
        card.appendChild(row);
        stage.replaceChildren(card);
        return;
      }
      card.appendChild(el('p', 'km-intro-card__lead',
        `${questions.length} questions about ${name}'s films, shows, books and games. Every answer comes from what ${name} actually tracks.`));
      const go = el('button', 'button km-start', data.mode === 'sample' ? `Start ${name}'s quiz` : 'Start the quiz');
      go.type = 'button';
      go.addEventListener('click', () => {
        report(data.mode === 'sample' ? 'know_me_sample_started' : 'know_me_started');
        showQuestion();
      });
      card.appendChild(go);
      stage.replaceChildren(card);
    }

    showIntro();
  }

  // ---------------------------------------------------------------- the owner's page

  function confirmTwice(button, question, action) {
    let armed = false;
    const label = button.textContent;
    button.addEventListener('click', async () => {
      if (!armed) {
        armed = true;
        button.textContent = question;
        button.classList.add('km-armed');
        setTimeout(() => { armed = false; button.textContent = label; button.classList.remove('km-armed'); }, 5000);
        return;
      }
      armed = false;
      button.disabled = true;
      try { await action(); } finally { button.disabled = false; button.textContent = label; }
    });
  }

  function wireOwner() {
    const make = document.querySelector('[data-km-make]');
    if (make) {
      const status = make.querySelector('[data-km-status]');
      make.addEventListener('submit', async event => {
        event.preventDefault();
        const button = make.querySelector('button[type="submit"]');
        button.disabled = true;
        say(status, 'Making your quiz…');
        try {
          const seed = Number(make.dataset.seed);
          await api('/api/know-me', { method: 'POST', member: true,
            body: { name: make.querySelector('[name="name"]').value, seed: seed > 0 ? seed : null } });
          window.location.href = '/know-me#share';
          window.location.reload();
        } catch (error) {
          say(status, error.message, 'error');
          button.disabled = false;
        }
      });
    }
    const app = document.getElementById('knowMeApp');
    if (!app || app.classList.contains('km-shared')) return;
    const shareSaid = app.querySelector('#share [data-km-status]');
    const urlField = app.querySelector('[data-km-url]');
    const copy = app.querySelector('[data-km-copy]');
    if (copy && urlField) {
      copy.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(urlField.value);
          say(shareSaid, 'Link copied. Paste it in the group chat.');
        } catch (error) {
          urlField.select();
          say(shareSaid, 'Select the link and copy it.');
        }
        report('know_me_shared');
      });
    }
    const native = app.querySelector('[data-km-share]');
    if (native && urlField && navigator.share) {
      native.hidden = false;
      native.addEventListener('click', async () => {
        try {
          await navigator.share({ title: 'How well do you know my taste?',
            text: 'I made a quiz from everything I watch, read and play. How many can you get right?', url: urlField.value });
          report('know_me_shared');
        } catch (error) { /* closed the share sheet */ }
      });
    }
    app.querySelectorAll('[data-km-link]').forEach(button => {
      button.addEventListener('click', async () => {
        const on = button.dataset.kmLink === 'on';
        button.disabled = true;
        try {
          await api('/api/know-me/link', { method: on ? 'POST' : 'DELETE', member: true });
          window.location.reload();
        } catch (error) {
          say(app.querySelector('[data-km-settings-status]') || shareSaid, error.message, 'error');
          button.disabled = false;
        }
      });
    });
    const settingsSaid = app.querySelector('[data-km-settings-status]');
    const rename = app.querySelector('[data-km-rename]');
    if (rename) {
      rename.addEventListener('submit', async event => {
        event.preventDefault();
        try {
          await api('/api/know-me', { method: 'PATCH', member: true, body: { name: rename.querySelector('input').value } });
          window.location.reload();
        } catch (error) { say(settingsSaid, error.message, 'error'); }
      });
    }
    const fresh = app.querySelector('[data-km-new]');
    if (fresh) {
      confirmTwice(fresh, 'Sure? This clears the board', async () => {
        try {
          await api('/api/know-me', { method: 'POST', member: true, body: { name: rename ? rename.querySelector('input').value : null } });
          window.location.reload();
        } catch (error) { say(settingsSaid, error.message, 'error'); }
      });
    }
    const remove = app.querySelector('[data-km-delete]');
    if (remove) {
      confirmTwice(remove, 'Sure? Press again to delete it', async () => {
        try {
          await api('/api/know-me', { method: 'DELETE', member: true });
          window.location.href = '/know-me';
        } catch (error) { say(settingsSaid, error.message, 'error'); }
      });
    }
    const questionsSaid = app.querySelector('[data-km-questions-status]');
    app.querySelectorAll('[data-km-drop]').forEach(button => {
      button.addEventListener('click', async () => {
        button.disabled = true;
        try {
          await api(`/api/know-me/questions/${Number(button.dataset.kmDrop)}`, { method: 'DELETE', member: true });
          window.location.reload();
        } catch (error) { say(questionsSaid, error.message, 'error'); button.disabled = false; }
      });
    });
    const boardSaid = app.querySelector('[data-km-board-status]');
    app.querySelectorAll('[data-km-hide]').forEach(button => {
      button.addEventListener('click', async () => {
        try {
          await api(`/api/know-me/plays/${Number(button.dataset.kmHide)}`, { method: 'PATCH', member: true,
            body: { hidden: button.dataset.hidden !== '1' } });
          window.location.reload();
        } catch (error) { say(boardSaid, error.message, 'error'); }
      });
    });
    app.querySelectorAll('[data-km-remove]').forEach(button => {
      confirmTwice(button, 'Sure?', async () => {
        try {
          await api(`/api/know-me/plays/${Number(button.dataset.kmRemove)}`, { method: 'DELETE', member: true });
          window.location.reload();
        } catch (error) { say(boardSaid, error.message, 'error'); }
      });
    });
  }

  function init() {
    const root = document.getElementById('knowMePlay');
    const data = readData();
    if (root && data && data.questions.length) startQuiz(root, data);
    wireOwner();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
