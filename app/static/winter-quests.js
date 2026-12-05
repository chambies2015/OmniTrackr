// Winter quests page (/winter-quests): the member's trail up the mountain, this week's three quests with the
// weekly swap, past weeks, and the Monday email switch. Data comes from GET /api/winter-quests?full=1
// (app/winter_quests.py). Guests get a sample trail. Server text is only ever set as textContent.
(function () {
  'use strict';

  const SVG = 'http://www.w3.org/2000/svg';
  const SAMPLE = {
    stamps: 23, max_stamps: 72, phase: 'on',
    markers: [{ at: 1, name: 'Trailhead' }, { at: 10, name: 'The frozen lake' }, { at: 22, name: 'Pine ridge' },
      { at: 36, name: 'The lookout' }, { at: 52, name: 'The summit' }],
  };
  const tz = () => -new Date().getTimezoneOffset();

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svg(tag, attrs) {
    const node = document.createElementNS(SVG, tag);
    Object.entries(attrs || {}).forEach(([key, value]) => node.setAttribute(key, String(value)));
    return node;
  }

  function plural(n, one, many) { return `${n} ${n === 1 ? one : many}`; }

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

  // How far up the trail a stamp total sits, 0 to 1. The summit marker is the top.
  function progress(stamps, markers) {
    const top = (markers && markers.length ? markers[markers.length - 1].at : 52) || 52;
    return Math.max(0, Math.min(1, (Number(stamps) || 0) / top));
  }

  // The mountain, the trail and its markers. Drawn once; the trail's walked part is a dash on the same path.
  const TRAIL = 'M40 330 C 140 320, 170 280, 250 282 S 380 300, 420 250 S 470 190, 560 200 S 690 214, 700 160 S 760 96, 830 104 S 900 70, 930 40';

  function map(data, label) {
    const box = svg('svg', { viewBox: '0 0 1000 360', class: 'wq-map__svg', role: 'img', 'aria-label': label });
    const defs = svg('defs');
    const sky = svg('linearGradient', { id: 'wqSky', x1: 0, y1: 0, x2: 0, y2: 1 });
    sky.appendChild(svg('stop', { offset: '0%', 'stop-color': '#0b1a2e' }));
    sky.appendChild(svg('stop', { offset: '100%', 'stop-color': '#1d3b5e' }));
    defs.appendChild(sky);
    box.appendChild(defs);
    box.appendChild(svg('rect', { x: 0, y: 0, width: 1000, height: 360, fill: 'url(#wqSky)' }));
    // A few stars, placed the same way every time.
    for (let i = 0; i < 26; i += 1) {
      box.appendChild(svg('circle', { cx: (i * 389) % 1000, cy: 12 + ((i * 137) % 120), r: i % 3 ? 1.1 : 1.8, class: 'wq-star' }));
    }
    box.appendChild(svg('path', { d: 'M0 360 L0 250 L120 190 L210 236 L330 140 L430 210 L520 120 L640 190 L760 70 L860 130 L930 30 L1000 90 L1000 360 Z', class: 'wq-ridge wq-ridge--back' }));
    box.appendChild(svg('path', { d: 'M0 360 L0 300 L150 250 L260 290 L400 230 L520 270 L640 220 L760 250 L880 200 L1000 230 L1000 360 Z', class: 'wq-ridge wq-ridge--front' }));
    box.appendChild(svg('path', { d: 'M930 30 L905 58 L918 54 L930 66 L944 52 L956 58 Z', class: 'wq-cap' }));
    const base = svg('path', { d: TRAIL, class: 'wq-trail', pathLength: 100 });
    box.appendChild(base);
    const walked = svg('path', { d: TRAIL, class: 'wq-trail wq-trail--walked', pathLength: 100 });
    const share = progress(data.stamps, data.markers) * 100;
    // Set as a style so it wins over the stylesheet (style attributes in markup are blocked by the CSP).
    walked.style.strokeDasharray = `${share} 100`;
    box.appendChild(walked);
    const markers = Array.isArray(data.markers) ? data.markers : [];
    const top = markers.length ? markers[markers.length - 1].at : 52;
    const placed = [];
    const stamps = Number(data.stamps) || 0;
    const nextAt = (markers.find(marker => stamps < marker.at) || {}).at;
    markers.forEach((marker, index) => {
      // Phones only label the next marker and the summit: the first two sit close together on the path.
      const flags = `${stamps >= marker.at ? ' wq-marker--reached' : ''}${marker.at === nextAt ? ' wq-marker--next' : ''}`
        + `${index === markers.length - 1 ? ' wq-marker--summit' : ''}`;
      const group = svg('g', { class: `wq-marker${flags}` });
      group.dataset.share = String(marker.at / top);
      group.appendChild(svg('circle', { r: 9, class: 'wq-marker__dot' }));
      // The first and last labels hang inwards so they never run off the edge on a narrow screen.
      const anchor = index === 0 ? 'start' : (index === markers.length - 1 ? 'end' : 'middle');
      const text = svg('text', { class: 'wq-marker__label', x: index === 0 ? -10 : (anchor === 'end' ? 14 : 0), y: index % 2 ? 26 : -16, 'text-anchor': anchor });
      text.textContent = marker.name;
      group.appendChild(text);
      box.appendChild(group);
      placed.push(group);
    });
    const walker = svg('g', { class: 'wq-walker' });
    walker.appendChild(svg('circle', { r: 13, class: 'wq-walker__halo' }));
    walker.appendChild(svg('circle', { r: 7, class: 'wq-walker__dot' }));
    box.appendChild(walker);
    // Positions need the path laid out, so they're set once the drawing is on the page.
    requestAnimationFrame(() => {
      try {
        const length = base.getTotalLength();
        placed.forEach(group => {
          const point = base.getPointAtLength(length * Number(group.dataset.share));
          group.setAttribute('transform', `translate(${point.x.toFixed(1)} ${point.y.toFixed(1)})`);
        });
        const at = base.getPointAtLength(length * share / 100);
        walker.setAttribute('transform', `translate(${at.x.toFixed(1)} ${at.y.toFixed(1)})`);
        if (!reducedMotion()) walked.classList.add('wq-trail--grow');
      } catch (error) { /* the drawing still shows without the dots */ }
    });
    return box;
  }

  function stampRow(count, className) {
    const row = el('span', className || 'wq-stamps');
    row.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < count; i += 1) row.appendChild(el('span', 'wq-stamp'));
    return row;
  }

  function questItem(quest, data, onSwap) {
    const item = el('li', `wq-quest wq-quest--t${quest.tier}${quest.done ? ' wq-quest--done' : ''}${quest.new ? ' wq-quest--new' : ''}`);
    const check = el('span', 'wq-quest__check', quest.done ? '✓' : '');
    check.setAttribute('aria-hidden', 'true');
    item.appendChild(check);
    const body = el('div', 'wq-quest__body');
    body.appendChild(el('strong', 'wq-quest__label', quest.label));
    body.appendChild(el('span', 'wq-quest__hint', quest.hint));
    if (!quest.done && quest.target > 1) {
      const meter = el('span', 'wq-quest__meter');
      const fill = el('span', 'wq-quest__fill');
      fill.dataset.share = String(Math.min(1, quest.count / quest.target));
      meter.appendChild(fill);
      body.appendChild(meter);
      body.appendChild(el('span', 'wq-quest__count', `${quest.count} of ${quest.target}`));
    }
    item.appendChild(body);
    const side = el('div', 'wq-quest__side');
    side.appendChild(stampRow(quest.stamps));
    side.appendChild(el('span', 'wq-sr', `${quest.done ? 'Done. ' : ''}${plural(quest.stamps, 'stamp', 'stamps')}`));
    if (data.can_swap && !quest.done && onSwap) {
      const swap = el('button', 'wq-swap', 'Swap');
      swap.type = 'button';
      swap.setAttribute('aria-label', `Swap “${quest.label}” for another quest`);
      swap.addEventListener('click', () => onSwap(quest.position, swap));
      side.appendChild(swap);
    }
    item.appendChild(side);
    return item;
  }

  function fillMeters(root) {
    // Widths come from data attributes: inline style attributes are blocked by the page's CSP.
    root.querySelectorAll('.wq-quest__fill').forEach(node => { node.style.width = `${Math.round(Number(node.dataset.share) * 100)}%`; });
  }

  function weekStrip(data) {
    const list = el('ol', 'wq-strip');
    list.setAttribute('aria-label', 'Stamps by week');
    (data.trail || []).forEach(week => {
      const item = el('li', `wq-strip__week${week.current ? ' wq-strip__week--now' : ''}${week.future ? ' wq-strip__week--future' : ''}`);
      item.appendChild(el('span', 'wq-strip__num', week.number));
      item.appendChild(el('span', 'wq-strip__stamps', week.future ? '' : week.stamps));
      item.title = `Week ${week.number}, ${week.name}: ${week.future ? 'still to come' : plural(week.stamps, 'stamp', 'stamps')}`;
      item.setAttribute('aria-label', item.title);
      list.appendChild(item);
    });
    return list;
  }

  function history(data) {
    const rows = Array.isArray(data.history) ? data.history : [];
    if (!rows.length) return null;
    const section = el('section', 'wq-past');
    section.appendChild(el('h2', null, 'Past weeks'));
    const list = el('ol', 'wq-past__list');
    rows.forEach(week => {
      const item = el('li', 'wq-past__week');
      const head = el('div', 'wq-past__head');
      head.appendChild(el('strong', null, `Week ${week.number}: ${week.name}`));
      head.appendChild(el('span', null, plural(week.stamps, 'stamp', 'stamps')));
      item.appendChild(head);
      const quests = el('ul', 'wq-past__quests');
      (week.quests || []).forEach(quest => quests.appendChild(el('li', quest.done ? 'is-done' : '', `${quest.done ? '✓' : '·'} ${quest.label}`)));
      item.appendChild(quests);
      list.appendChild(item);
    });
    section.appendChild(list);
    return section;
  }

  function reminders(data, onChange) {
    const box = el('div', 'wq-remind');
    const on = Boolean(data.remind && data.remind.email);
    box.appendChild(el('p', null, on
      ? 'You get an email on Monday mornings when new quests are up.'
      : 'Want a short email on Monday mornings with the week’s three quests?'));
    const button = el('button', on ? 'wq-btn wq-btn--quiet' : 'wq-btn', on ? 'Stop the Monday email' : 'Email me on Mondays');
    button.type = 'button';
    button.addEventListener('click', () => onChange({ email: !on }, button));
    box.appendChild(button);
    // The Monday notification is turned on from the home card. This is the place to turn it off again:
    // it goes out whatever the browser's other notification switches say.
    if (data.remind && data.remind.push) {
      box.appendChild(el('p', 'wq-remind__push', 'This account also gets a notification on Monday mornings.'));
      const stop = el('button', 'wq-btn wq-btn--quiet', 'Stop the Monday notification');
      stop.type = 'button';
      stop.addEventListener('click', () => onChange({ push: false }, stop));
      box.appendChild(stop);
    }
    return box;
  }

  function render(root, data, status) {
    root.replaceChildren();
    if (!data || data.show === false && !data.hidden) {
      root.appendChild(el('p', 'wq-empty', 'Your trail shows up here while the quests are running, December 28 to February 28. '
        + 'It needs at least one title in your library.'));
      const go = el('a', 'wq-btn', 'Open my library');
      go.href = '/';
      root.appendChild(go);
      return;
    }
    const top = el('div', 'wq-top');
    const stats = el('div', 'wq-tally');
    stats.appendChild(el('span', 'wq-tally__num', data.stamps || 0));
    stats.appendChild(el('span', 'wq-tally__label', `stamp${data.stamps === 1 ? '' : 's'} of ${data.max_stamps}`));
    top.appendChild(stats);
    const where = el('div', 'wq-where');
    if (data.marker) where.appendChild(el('p', 'wq-where__now', `You're at ${data.marker.name.toLowerCase()}.`));
    if (data.next_marker) {
      where.appendChild(el('p', 'wq-where__next', `${plural(data.next_marker.left, 'stamp', 'stamps')} to ${data.next_marker.name.toLowerCase()}.`));
    } else if (data.phase !== 'soon') {
      where.appendChild(el('p', 'wq-where__next', 'You made it to the summit.'));
    }
    top.appendChild(where);
    root.appendChild(top);
    const drawing = el('div', 'wq-map');
    drawing.appendChild(map(data, `Your trail: ${plural(data.stamps || 0, 'stamp', 'stamps')}${data.marker ? `, at ${data.marker.name}` : ''}`));
    root.appendChild(drawing);
    if (data.trail && data.trail.length) root.appendChild(weekStrip(data));

    if (data.phase === 'soon') {
      root.appendChild(el('p', 'wq-line', data.line));
    } else if (data.phase === 'over') {
      root.appendChild(el('p', 'wq-line', data.line));
    } else if (data.week) {
      const week = el('section', 'wq-week');
      const head = el('div', 'wq-week__head');
      const titles = el('div');
      titles.appendChild(el('p', 'wq-eyebrow', `Week ${data.week.number} of ${data.weeks}`));
      titles.appendChild(el('h2', null, data.week.name));
      if (data.week.line) titles.appendChild(el('p', 'wq-week__line', data.week.line));
      head.appendChild(titles);
      const left = data.week.days_left;
      head.appendChild(el('span', 'wq-week__left', left === 0 ? 'Last day' : `${plural(left, 'day', 'days')} left`));
      week.appendChild(head);
      const list = el('ol', 'wq-quests');
      (data.quests || []).forEach(quest => list.appendChild(questItem(quest, data, (position, button) => swap(root, position, button))));
      week.appendChild(list);
      const bonus = el('p', 'wq-bonus', data.status === 'swept'
        ? `All three done. That's ${data.week.stamps} stamps this week, bonus included.`
        : `Do all three for ${data.bonus} bonus stamps.${data.can_swap ? ' You can swap one quest this week.' : ''}`);
      week.appendChild(bonus);
      root.appendChild(week);
    }
    if (data.phase !== 'over') root.appendChild(reminders(data, (change, button) => remind(root, change, button)));
    const past = history(data);
    if (past) root.appendChild(past);
    const note = el('p', 'wq-status');
    note.setAttribute('role', 'status');
    note.textContent = status || '';
    root.appendChild(note);
    fillMeters(root);
  }

  async function load(root, status) {
    try {
      const response = await fetch(`/api/winter-quests?full=1&tz=${encodeURIComponent(tz())}`, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
      if (response.status === 401) {
        root.replaceChildren(el('p', 'wq-empty', 'Sign in again to see your trail.'));
        return;
      }
      const data = await response.json();
      render(root, data, status);
      if (data && (data.quests || []).some(quest => quest.new)) {
        send('POST', '/api/winter-quests/seen', { tz: tz() }).catch(() => {});
      }
    } catch (error) {
      root.replaceChildren(el('p', 'wq-empty', 'Your trail didn’t load. Refresh the page to try again.'));
    }
  }

  async function swap(root, position, button) {
    button.disabled = true;
    try {
      const data = await send('POST', '/api/winter-quests/swap', { position, tz: tz() });
      render(root, data, 'Swapped. That’s your swap for this week.');
    } catch (error) {
      button.disabled = false;
      const status = root.querySelector('.wq-status');
      if (status) status.textContent = error.message;
    }
  }

  async function remind(root, change, button) {
    button.disabled = true;
    try {
      const data = await send('POST', '/api/winter-quests/remind', { ...change, tz: tz() });
      render(root, data, change.push === false ? 'The Monday notification is off.'
        : (change.email ? 'Done. Look for it on Monday morning.' : 'The Monday email is off.'));
    } catch (error) {
      button.disabled = false;
      const status = root.querySelector('.wq-status');
      if (status) status.textContent = error.message;
    }
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { progress, plural };
  if (typeof document === 'undefined') return;

  function start() {
    const mine = document.querySelector('[data-wq-mine]');
    if (mine) load(mine);
    const sample = document.querySelector('[data-wq-sample]');
    if (sample) sample.appendChild(map(SAMPLE, 'A sample trail with 23 stamps, past pine ridge'));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
})();
