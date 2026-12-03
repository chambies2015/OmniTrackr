// Time capsule pages (/time-capsule, /time-capsule/<id>, /time-capsule/s/<token>). The pages are drawn on the
// server; this script seals, shares, tucks notes in and keeps a guest's draft in the browser until they have an
// account. Nothing from the server is ever set as HTML.
(function () {
  'use strict';

  const DRAFT_KEY = 'omnitrackr_capsule_draft';
  const PROMISES_MAX = 3;
  const PROMPT_KEYS = ['now', 'push', 'stay', 'guess'];

  // Promises kept in the order they were ticked, never more than three.
  function togglePromise(list, value) {
    if (list.includes(value)) return list.filter(entry => entry !== value);
    if (list.length >= PROMISES_MAX) return list;
    return list.concat([value]);
  }

  function parsePromise(value) {
    const match = /^([a-z-]{1,20}):([1-9]\d{0,9})$/.exec(String(value || ''));
    if (!match || Number(match[2]) > 2147483647) return null;
    return { category: match[1], id: Number(match[2]) };
  }

  function safeCapsulePath(path) {
    return typeof path === 'string' && /^\/time-capsule\/[1-9]\d{0,9}$/.test(path) ? path : '/time-capsule';
  }

  function tzMinutes(date) {
    // Minutes east of UTC, the way the server stores it.
    const offset = -(date || new Date()).getTimezoneOffset();
    return Number.isFinite(offset) ? Math.max(-840, Math.min(840, offset)) : 0;
  }

  if (typeof module === 'object' && module.exports) {
    module.exports = { togglePromise, parsePromise, safeCapsulePath, tzMinutes, PROMISES_MAX, DRAFT_KEY };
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
    if (event.target.closest && event.target.closest('[data-capsule-signup]')) report('capsule_signup_clicked');
  });

  async function api(path, options = {}) {
    const init = { method: options.method || 'GET', credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (options.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, init);
    if (response.status === 401 && options.member) {
      window.location.href = `/?next=${encodeURIComponent(window.location.pathname)}#login`;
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

  function readDraft() {
    try {
      const raw = window.localStorage.getItem(DRAFT_KEY);
      const draft = raw ? JSON.parse(raw) : null;
      return draft && typeof draft === 'object' ? draft : null;
    } catch (error) { return null; }
  }

  function writeDraft(draft) {
    try { window.localStorage.setItem(DRAFT_KEY, JSON.stringify(draft)); } catch (error) { /* private mode */ }
  }

  function clearDraft() {
    try { window.localStorage.removeItem(DRAFT_KEY); } catch (error) { /* private mode */ }
  }

  function say(node, text, tone) {
    if (!node) return;
    node.textContent = text || '';
    if (tone) node.dataset.tone = tone; else delete node.dataset.tone;
  }

  function counter(field, out) {
    if (!field || !out) return;
    const update = () => { out.textContent = String(field.value.length); };
    field.addEventListener('input', update);
    update();
  }

  // ------------------------------------------------------------------ writing and sealing

  function setupForm(form) {
    const member = form.dataset.member === '1';
    const status = form.querySelector('[data-capsule-status]');
    const letter = form.querySelector('[data-capsule-letter]');
    const answers = Array.from(form.querySelectorAll('[data-capsule-answer]'));
    const boxes = Array.from(form.querySelectorAll('[data-capsule-promise]'));
    const picked = form.querySelector('[data-capsule-picked]');
    let promises = [];

    const draft = readDraft();
    if (draft) {
      if (letter && typeof draft.letter === 'string' && !letter.value) letter.value = draft.letter.slice(0, 2000);
      for (const field of answers) {
        const value = draft.answers && draft.answers[field.dataset.capsuleAnswer];
        if (typeof value === 'string' && !field.value) field.value = value.slice(0, 200);
      }
      if (typeof draft.length === 'string') {
        const radio = form.querySelector(`input[name="length"][value="${CSS.escape(draft.length)}"]`);
        if (radio) radio.checked = true;
      }
      if (member && (draft.letter || draft.answers)) {
        say(status, 'We kept what you wrote before you made your account. Check it over and seal it.');
      }
    }
    counter(letter, form.querySelector('[data-capsule-count]'));

    function collect() {
      const out = { letter: letter ? letter.value : '', answers: {}, length: 'year' };
      for (const field of answers) {
        if (PROMPT_KEYS.includes(field.dataset.capsuleAnswer) && field.value.trim()) out.answers[field.dataset.capsuleAnswer] = field.value;
      }
      const length = form.querySelector('input[name="length"]:checked');
      if (length) out.length = length.value;
      return out;
    }

    let saveTimer = 0;
    form.addEventListener('input', () => {
      window.clearTimeout(saveTimer);
      saveTimer = window.setTimeout(() => writeDraft(collect()), 400);
    });
    form.addEventListener('change', () => writeDraft(collect()));

    function refreshPicked() {
      for (const box of boxes) {
        box.checked = promises.includes(box.value);
        box.disabled = !box.checked && promises.length >= PROMISES_MAX;
      }
      if (picked) picked.textContent = `${promises.length} of ${PROMISES_MAX} picked`;
    }
    for (const box of boxes) {
      box.addEventListener('change', () => {
        promises = togglePromise(promises, box.value);
        refreshPicked();
      });
    }
    refreshPicked();

    const filter = form.querySelector('[data-capsule-filter]');
    if (filter) {
      filter.addEventListener('input', () => {
        const words = filter.value.trim().toLowerCase();
        for (const item of form.querySelectorAll('[data-capsule-options] > li')) {
          item.hidden = Boolean(words) && !item.textContent.toLowerCase().includes(words);
        }
      });
    }

    form.addEventListener('submit', async event => {
      event.preventDefault();
      const body = collect();
      if (!body.letter.trim() && !Object.keys(body.answers).length) {
        say(status, 'Write the letter or answer one of the questions first.', 'error');
        (letter || answers[0])?.focus();
        return;
      }
      writeDraft(body);
      if (!member) {
        report('capsule_signup_clicked');
        window.location.href = `/?next=${encodeURIComponent('/time-capsule')}#signup`;
        return;
      }
      const go = form.querySelector('button[type="submit"]');
      if (go) go.disabled = true;
      say(status, 'Sealing it…');
      try {
        const nameField = form.querySelector('input[name="name"]');
        const result = await api('/api/time-capsule', {
          method: 'POST', member: true,
          body: {
            name: nameField ? nameField.value : '', letter: body.letter, answers: body.answers, length: body.length,
            promises: promises.map(parsePromise).filter(Boolean), tz_minutes: tzMinutes(),
          },
        });
        clearDraft();
        window.location.href = `${safeCapsulePath(result.path)}?sealed=1`;
      } catch (error) {
        say(status, error.message, 'error');
        if (go) go.disabled = false;
      }
    });
  }

  // ------------------------------------------------------------------ the owner's capsule page

  function setupOwner(root) {
    const id = Number(root.dataset.id);
    if (!Number.isInteger(id) || id <= 0) return;
    const base = `/api/time-capsule/${id}`;

    if (root.dataset.view === 'open' && root.dataset.first === '1') {
      api(`${base}/read`, { method: 'POST', member: true }).catch(() => {});
    }

    const share = root.querySelector('#share');
    const shareSaid = share ? share.querySelector('[data-capsule-status]') : null;
    const urlField = root.querySelector('[data-capsule-url]');
    const copy = root.querySelector('[data-capsule-copy]');
    if (copy && urlField) {
      copy.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(urlField.value);
          say(shareSaid, 'Link copied.');
        } catch (error) {
          urlField.select();
          say(shareSaid, 'Select the link and copy it.');
        }
        report('capsule_shared');
      });
    }
    const native = root.querySelector('[data-capsule-share]');
    if (native && urlField && navigator.share) {
      native.hidden = false;
      native.addEventListener('click', async () => {
        try {
          await navigator.share({ title: 'My time capsule', text: 'I sealed a time capsule. Tuck a note in for me to read when it opens.', url: urlField.value });
          report('capsule_shared');
        } catch (error) { /* closed the share sheet */ }
      });
    }
    const story = root.querySelector('[data-capsule-story]');
    if (story) {
      story.addEventListener('click', async () => {
        const src = story.dataset.src || '';
        if (!/^\/time-capsule\/s\/[A-Za-z0-9_-]{16,40}\/story\.png$/.test(src)) return;
        story.disabled = true;
        say(shareSaid, 'Getting your picture ready…');
        try {
          const response = await fetch(src, { credentials: 'same-origin' });
          if (!response.ok) throw new Error(String(response.status));
          const blob = await response.blob();
          const file = typeof File === 'function' ? new File([blob], 'time-capsule.png', { type: 'image/png' }) : null;
          report('capsule_story_saved');
          if (file && navigator.canShare && navigator.canShare({ files: [file] })) {
            try {
              await navigator.share({ files: [file], title: 'My time capsule' });
              say(shareSaid, 'Add a link sticker with your capsule link so people can tap through.');
            } catch (error) {
              say(shareSaid, error && error.name === 'AbortError' ? '' : 'Sharing didn’t open. Try again.');
            }
          } else {
            const link = document.createElement('a');
            link.href = URL.createObjectURL(blob);
            link.download = 'time-capsule.png';
            document.body.appendChild(link);
            link.click();
            link.remove();
            window.setTimeout(() => URL.revokeObjectURL(link.href), 4000);
            say(shareSaid, 'Picture saved. Post it with a link sticker for your capsule link.');
          }
        } catch (error) {
          say(shareSaid, 'The picture didn’t load. Try again in a minute.', 'error');
        } finally {
          story.disabled = false;
        }
      });
    }
    for (const control of root.querySelectorAll('[data-capsule-link]')) {
      control.addEventListener('click', async () => {
        control.disabled = true;
        try {
          await api(`${base}/link`, { method: control.dataset.capsuleLink === 'off' ? 'DELETE' : 'POST', member: true });
          window.location.reload();
        } catch (error) {
          say(shareSaid, error.message, 'error');
          control.disabled = false;
        }
      });
    }
    for (const toggle of root.querySelectorAll('[data-capsule-setting]')) {
      toggle.addEventListener('change', async () => {
        const key = toggle.dataset.capsuleSetting;
        if (key !== 'notes_open' && key !== 'show_inside') return;
        toggle.disabled = true;
        try {
          await api(base, { method: 'PATCH', member: true, body: { [key]: toggle.checked } });
          say(shareSaid, 'Saved.');
        } catch (error) {
          toggle.checked = !toggle.checked;
          say(shareSaid, error.message, 'error');
        } finally {
          toggle.disabled = false;
        }
      });
    }
    const del = root.querySelector('[data-capsule-delete]');
    const sure = root.querySelector('[data-capsule-delete-confirm]');
    if (del && sure) {
      const said = sure.closest('section').querySelector('[data-capsule-status]');
      del.addEventListener('click', () => {
        sure.hidden = false;
        del.textContent = 'Keep it';
        del.dataset.armed = del.dataset.armed === '1' ? '' : '1';
        if (!del.dataset.armed) { sure.hidden = true; del.textContent = 'Delete it'; return; }
        sure.focus();
      });
      sure.addEventListener('click', async () => {
        sure.disabled = true;
        try {
          await api(base, { method: 'DELETE', member: true });
          window.location.href = '/time-capsule';
        } catch (error) {
          say(said, error.message, 'error');
          sure.disabled = false;
        }
      });
    }
    for (const control of root.querySelectorAll('[data-capsule-note]')) {
      control.addEventListener('click', async () => {
        const noteId = Number(control.dataset.capsuleNote);
        const action = control.dataset.action;
        if (!Number.isInteger(noteId) || noteId <= 0 || !['hide', 'show', 'delete'].includes(action)) return;
        control.disabled = true;
        try {
          if (action === 'delete') {
            await api(`${base}/notes/${noteId}`, { method: 'DELETE', member: true });
            control.closest('li')?.remove();
          } else {
            await api(`${base}/notes/${noteId}`, { method: 'PATCH', member: true, body: { action } });
            const item = control.closest('li');
            item?.classList.toggle('tc-note--hidden', action === 'hide');
            control.dataset.action = action === 'hide' ? 'show' : 'hide';
            control.textContent = action === 'hide' ? 'Show it again' : 'Hide it';
          }
        } catch (error) {
          control.textContent = error.message;
        } finally {
          control.disabled = false;
        }
      });
    }
  }

  // ------------------------------------------------------------------ tucking a note into someone's capsule

  function setupTuck(form) {
    const token = form.dataset.token || '';
    if (!/^[A-Za-z0-9_-]{16,40}$/.test(token)) return;
    const status = form.querySelector('[data-capsule-status]');
    const note = form.querySelector('textarea[name="note"]');
    counter(note, form.querySelector('[data-capsule-count]'));
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const name = form.querySelector('input[name="name"]');
      if (name && !name.value.trim()) {
        say(status, 'Add your name so they know who wrote it.', 'error');
        name.focus();
        return;
      }
      if (!note.value.trim()) {
        say(status, 'Write a few words first.', 'error');
        note.focus();
        return;
      }
      const go = form.querySelector('button[type="submit"]');
      go.disabled = true;
      say(status, 'Tucking it in…');
      try {
        const result = await api(`/api/time-capsule/s/${token}/notes`, {
          method: 'POST',
          body: { name: name ? name.value : null, note: note.value, website: form.querySelector('input[name="website"]')?.value || '' },
        });
        say(status, result.new ? 'Tucked in. They’ll read it on opening day.' : 'Your note is changed.');
        go.textContent = 'Save my note';
      } catch (error) {
        say(status, error.message, 'error');
      } finally {
        go.disabled = false;
      }
    });
    const untuck = form.querySelector('[data-capsule-untuck]');
    if (untuck) {
      untuck.addEventListener('click', async () => {
        untuck.disabled = true;
        try {
          await api(`/api/time-capsule/s/${token}/notes`, { method: 'DELETE', member: true });
          note.value = '';
          say(status, 'Your note is out of the capsule.');
          untuck.remove();
        } catch (error) {
          say(status, error.message, 'error');
          untuck.disabled = false;
        }
      });
    }
  }

  // The wait meter's width comes from the page as a number; inline styles aren't allowed by the page's policy.
  document.querySelectorAll('[data-capsule-progress]').forEach(bar => {
    const value = Number(bar.dataset.capsuleProgress);
    if (Number.isFinite(value)) bar.style.setProperty('--tc-progress', String(Math.max(0.02, Math.min(1, value))));
  });
  document.querySelectorAll('[data-capsule-form]').forEach(setupForm);
  document.querySelectorAll('[data-capsule-tuck]').forEach(setupTuck);
  const root = document.getElementById('capsuleApp');
  if (root && (root.dataset.view === 'sealed' || root.dataset.view === 'open')) setupOwner(root);
})();
