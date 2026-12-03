// /supporters: count visits and Ko-fi button presses (anonymous daily counters, nothing about the visitor),
// a line with the member's own numbers when signed in, a Ko-fi bar on phones, and the "Try it on" preview,
// which only changes classes on this page.
(function () {
  'use strict';

  const PLACE = /^[a-z_]{1,16}$/;

  function beacon(url, body) {
    try {
      if (navigator.sendBeacon) navigator.sendBeacon(url, new Blob([JSON.stringify(body)], { type: 'application/json' }));
    } catch (error) { /* counting is optional */ }
  }

  // Where this visit came from: ?from= on our own links, else this site or somewhere outside.
  function visitSource(search, referrer, origin) {
    const from = new URLSearchParams(search || '').get('from');
    if (from && PLACE.test(from)) return from;
    try {
      if (referrer && new URL(referrer).origin === origin) return 'site';
    } catch (error) { /* unreadable referrer */ }
    return 'outside';
  }

  function memberLine(me) {
    if (!me || typeof me !== 'object') return '';
    const titles = Number(me.titles) || 0;
    const days = Number(me.days) || 0;
    if (me.supporter) return 'You already support OmniTrackr. Thank you! Your perks are in Account → Supporter.';
    if (titles < 5) return '';
    const visits = days >= 5 ? ` and opened it on ${days.toLocaleString()} different days` : '';
    const line = `you've tracked ${titles.toLocaleString()} titles on OmniTrackr${visits}.`;
    if (typeof me.since === 'string' && me.since) return `Since ${me.since}, ${line}`;
    return line.charAt(0).toUpperCase() + line.slice(1);
  }

  // ------------------------------------------------------------------ "Try it on" words

  const NAMES = {
    default: 'Default', lagoon: 'Lagoon', sunset: 'Sunset', sakura: 'Sakura', ocean: 'Ocean', forest: 'Forest', crimson: 'Crimson',
    gilded: 'Gilded', midnight: 'Midnight', matinee: 'Matinee',
    violet: 'violet', teal: 'teal', amber: 'amber', rose: 'rose', sky: 'sky', emerald: 'emerald', coral: 'coral', gold: 'gold',
    aurora: 'aurora', filmstrip: 'film strip', pixels: 'pixels', pages: 'pages', vinyl: 'vinyl', stars: 'stars',
    neon: 'neon', marquee: 'marquee', comic: 'comic', halo: 'halo', film: 'film reel', sparkle: 'sparkle', pixel: 'pixel', orbit: 'orbit',
  };
  const MEMBER_ONLY = { theme: ['midnight', 'matinee'], banner: ['neon', 'marquee', 'comic'], frame: ['neon', 'orbit'] };
  const DEFAULT_LOOK = { theme: 'default', accent: 'violet', banner: 'aurora', frame: 'halo' };

  function nameOf(value) {
    return NAMES[value] || String(value || '');
  }

  function listWords(parts) {
    if (parts.length <= 1) return parts.join('');
    return `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
  }

  // "Your look: the Sakura theme, gold, the film strip banner and the halo frame."
  function lookSummary(picked) {
    const parts = [];
    if (picked.theme && picked.theme !== 'default') parts.push(`the ${nameOf(picked.theme)} theme`);
    if (picked.accent) parts.push(nameOf(picked.accent));
    if (picked.banner && picked.banner !== 'none') parts.push(`the ${nameOf(picked.banner)} banner`);
    if (picked.frame && picked.frame !== 'none') parts.push(`the ${nameOf(picked.frame)} frame`);
    return parts.length ? `Your look: ${listWords(parts)}.` : '';
  }

  // Which way of supporting covers the picks, so the button never sells a look the payment won't switch on.
  function keepPlan(picked, founding) {
    const members = [];
    Object.keys(MEMBER_ONLY).forEach(kind => {
      if (MEMBER_ONLY[kind].includes(picked[kind])) members.push(`${nameOf(picked[kind])} ${kind}`);
    });
    const gold = picked.accent === 'gold' || picked.theme === 'gilded';
    if (gold && !founding) {
      return {
        place: 'tiers', label: 'Keep this look with Director\'s Cut, $10 a month ↗',
        need: 'Gold comes after six months of support, or from the first month with Director\'s Cut.',
      };
    }
    if (members.length) {
      const what = listWords(members);
      const verb = members.length === 1 ? 'comes' : 'come';
      return {
        place: 'tiers', label: 'Keep this look with Popcorn, $3 a month ↗',
        need: `The ${what} ${verb} with a monthly membership. Popcorn, the first tier, has ${members.length === 1 ? 'it' : 'them'}.`,
      };
    }
    return {
      place: 'kofi', label: 'Keep this look: buy a $3 coffee ↗',
      need: gold ? 'Gold is yours from the first coffee, because support before 2027 makes you a founding supporter.' : '',
    };
  }

  // A saved look from the server or this device, with anything unknown left at the default.
  function readLook(value) {
    const look = { ...DEFAULT_LOOK };
    if (!value || typeof value !== 'object') return look;
    Object.keys(look).forEach(kind => {
      const pick = value[kind];
      if (typeof pick === 'string' && /^[a-z_]{1,16}$/.test(pick)) look[kind] = pick;
    });
    return look;
  }

  function codeWords(me) {
    if (!me || typeof me.code !== 'string' || !/^OT-\d{1,10}-[0-9a-f]{6}$/i.test(me.code)) return null;
    const email = typeof me.email === 'string' && me.email.includes('@') ? me.email : '';
    return { email, code: me.code };
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { visitSource, memberLine, lookSummary, keepPlan, readLook, codeWords };
    return;
  }

  try {
    const key = 'ot-supporters-seen';
    if (!window.sessionStorage.getItem(key)) {
      window.sessionStorage.setItem(key, '1');
      beacon('/api/support/event', { event: 'page_seen', place: visitSource(window.location.search, document.referrer, window.location.origin) });
    }
  } catch (error) { /* storage blocked: skip the count rather than count twice */ }

  document.querySelectorAll('[data-kofi]').forEach(link => {
    link.addEventListener('click', () => {
      beacon('/api/funnel', { event: 'supporters_kofi_clicked' });
      const place = link.getAttribute('data-kofi-place');
      if (place && PLACE.test(place)) beacon('/api/support/event', { event: 'page_kofi', place });
    });
  });

  // The signed-in member's own numbers, name and supporter code. Null when signed out.
  const meReady = fetch('/api/support/me', { credentials: 'same-origin', headers: { Accept: 'application/json' } })
    .then(response => (response.ok ? response.json() : null))
    .then(me => (me && typeof me === 'object' ? me : null))
    .catch(() => null);  // signed out or offline: the page reads the same without it

  const meLine = document.querySelector('[data-support-me]');
  if (meLine) {
    meReady.then(me => {
      const text = memberLine(me);
      if (!text) return;
      meLine.textContent = text;
      meLine.hidden = false;
    });
  }

  function copyButton(code) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'support-code__copy';
    button.textContent = 'Copy code';
    button.addEventListener('click', () => {
      try {
        navigator.clipboard.writeText(code).then(() => { button.textContent = 'Copied'; }, () => { button.textContent = code; });
      } catch (error) {
        button.textContent = code;
      }
    });
    return button;
  }

  // "Pay on Ko-fi with maya@example.com ... Another email? Put OT-12-ab34cd in your Ko-fi message", with a copy button.
  function codeLine(node, words) {
    node.replaceChildren();
    if (words.email) {
      node.append('Pay on Ko-fi with ');
      const email = document.createElement('strong');
      email.textContent = words.email;
      node.append(email, ' and your perks switch on by themselves. Another email? Put ');
    } else {
      node.append('Put ');
    }
    const code = document.createElement('code');
    code.textContent = words.code;
    node.append(code, ' in your Ko-fi message. ', copyButton(words.code));
  }

  const heroCode = document.querySelector('[data-support-code]');
  if (heroCode) {
    meReady.then(me => {
      const words = codeWords(me);
      if (!words || me.supporter) return;
      codeLine(heroCode, words);
      heroCode.hidden = false;
    });
  }

  const sticky = document.querySelector('[data-support-sticky]');
  const heroActions = document.querySelector('[data-support-hero-actions]');
  if (sticky && heroActions && typeof IntersectionObserver === 'function') {
    document.body.classList.add('has-sticky');
    new IntersectionObserver(entries => {
      entries.forEach(entry => { sticky.hidden = entry.isIntersecting || entry.boundingClientRect.top > 0; });
    }).observe(heroActions);
  }

  const NAME = /^[a-z_]{1,16}$/;
  const LOOK_KEY = 'ot-try-look';
  const profile = document.querySelector('[data-try-profile]');
  const banner = document.querySelector('[data-try-banner]');
  const frame = document.querySelector('[data-try-frame]');
  const app = document.querySelector('[data-try-app]');
  const night = document.querySelector('[data-try-night]');
  const stage = document.querySelector('.support-try__stage');
  if (!profile || !banner || !frame || !app || !stage) return;

  function storedLook() {
    try {
      const saved = JSON.parse(window.localStorage.getItem(LOOK_KEY) || 'null');
      return saved && typeof saved === 'object' && saved.look ? saved : null;
    } catch (error) {
      return null;
    }
  }

  // pending: picked while signed out, so the app sends it to the account at the next sign-in (supporter.js).
  function storeLook(look, pending) {
    try {
      window.localStorage.setItem(LOOK_KEY, JSON.stringify({ look, pending: Boolean(pending), at: Date.now() }));
    } catch (error) { /* private mode: the look is kept on the account only */ }
  }

  const fromDevice = storedLook();
  const picked = readLook(fromDevice && fromDevice.look);
  const keep = document.querySelector('[data-try-keep]');
  const founding = Boolean(keep && keep.getAttribute('data-founding') === '1');
  let member = null;

  function swapClass(node, prefix, value) {
    Array.from(node.classList).filter(name => name.startsWith(prefix)).forEach(name => node.classList.remove(name));
    if (value) node.classList.add(prefix + value);
  }

  function safeKofi(url) {
    try {
      const parsed = new URL(url);
      return parsed.protocol === 'https:' && parsed.hostname === 'ko-fi.com' ? parsed.href : null;
    } catch (error) {
      return null;
    }
  }

  function renderKeep() {
    if (!keep) return;
    const plan = keepPlan(picked, founding);
    const summary = keep.querySelector('[data-try-summary]');
    if (summary) summary.textContent = lookSummary(picked);
    const need = keep.querySelector('[data-try-need]');
    if (need) {
      need.textContent = plan.need;
      need.hidden = !plan.need;
    }
    const go = keep.querySelector('[data-try-go]');
    if (go) {
      go.textContent = plan.label;
      const url = safeKofi(keep.getAttribute(plan.place === 'tiers' ? 'data-tiers-url' : 'data-kofi-url'));
      if (url) go.href = url;
    }
  }

  function render() {
    swapClass(profile, 'support-try__profile--', picked.accent);
    swapClass(app, 'support-try__app--', picked.theme);
    app.classList.toggle('support-try__app--light', !!night && !night.checked);
    banner.hidden = picked.banner === 'none';
    if (picked.banner !== 'none') swapClass(banner, 'profile-banner--', picked.banner);
    swapClass(frame, 'avatar-frame--', picked.frame === 'none' ? '' : picked.frame);
    const art = frame.querySelector('.avatar-frame__art');
    if (art) art.hidden = picked.frame === 'none';
    renderKeep();
  }

  function pressChips() {
    document.querySelectorAll('[data-try]').forEach(button => {
      const kind = button.getAttribute('data-try');
      button.setAttribute('aria-pressed', picked[kind] === button.getAttribute('data-value') ? 'true' : 'false');
    });
  }

  function setLook(look) {
    Object.assign(picked, readLook(look));
    pressChips();
    render();
  }

  document.querySelectorAll('[data-try]').forEach(button => {
    button.addEventListener('click', () => {
      const kind = button.getAttribute('data-try');
      const value = button.getAttribute('data-value');
      if (!Object.prototype.hasOwnProperty.call(picked, kind) || !NAME.test(value || '')) return;
      picked[kind] = value;
      pressChips();
      render();
    });
  });
  if (night) night.addEventListener('change', render);

  function saveToAccount(look) {
    return fetch('/api/support/look', {
      method: 'POST', credentials: 'same-origin', keepalive: true,
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(look),
    }).then(response => response.ok).catch(() => false);
  }

  function showAfter(text, words) {
    const after = keep && keep.querySelector('[data-try-after]');
    if (!after) return;
    after.replaceChildren();
    const lead = document.createElement('p');
    lead.textContent = text;
    after.appendChild(lead);
    if (words) {
      const line = document.createElement('p');
      line.className = 'support-code';
      codeLine(line, words);
      after.appendChild(line);
    }
    after.hidden = false;
    const hint = keep.querySelector('[data-try-hint]');
    if (hint) hint.hidden = true;
  }

  const go = keep && keep.querySelector('[data-try-go]');
  if (go) {
    go.addEventListener('click', () => {
      const look = { ...picked };
      const words = codeWords(member);
      if (member && !member.supporter) {
        storeLook(look, false);
        saveToAccount(look).then(saved => {
          if (!saved) storeLook(look, true);
        });
        showAfter('Saved. Ko-fi opened in a new tab, and this look goes on by itself as soon as your perks switch on.', words);
        return;
      }
      storeLook(look, true);
      showAfter('Ko-fi opened in a new tab. Pay with the email you use on OmniTrackr and your perks switch on by themselves. '
        + 'Your picks are kept on this device, so log in here and they move to your account.', null);
    });
  }

  meReady.then(me => {
    member = me;
    if (!me) return;
    if (typeof me.username === 'string' && me.username) {
      const name = document.querySelector('[data-try-name]');
      const initial = document.querySelector('[data-try-initial]');
      if (name) name.textContent = me.username;
      if (initial) initial.textContent = me.username.charAt(0).toUpperCase();
    }
    // The account's saved look wins over this device's, unless this device's is newer and not sent yet.
    if (me.look && !(fromDevice && fromDevice.pending)) setLook(me.look);
    const hint = keep && keep.querySelector('[data-try-hint]');
    if (me.supporter) {
      if (go) go.hidden = true;
      if (hint) {
        hint.replaceChildren('You already support OmniTrackr, thank you. Set any of these in ');
        const link = document.createElement('a');
        link.href = '/#supporter';
        link.textContent = 'Account → Supporter';
        hint.append(link, '.');
      }
      return;
    }
    if (hint) hint.textContent = 'Press it and your look is saved to your account. It goes on by itself the moment your perks switch on.';
    if (fromDevice && fromDevice.pending && fromDevice.look) {
      saveToAccount(readLook(fromDevice.look)).then(saved => { if (saved) storeLook(readLook(fromDevice.look), false); });
    }
  });

  stage.classList.add('is-ready');
  pressChips();
  render();
})();
