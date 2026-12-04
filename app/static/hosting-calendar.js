// The 2027 hosting calendar: counts Ko-fi presses (anonymous daily counters), lets a supporter with days left
// press an open day to fill in the pick form, and copies or shares the link to a picked day.
// The page works without it: the form takes a typed date.
(function () {
  'use strict';

  function beacon(url, body) {
    try {
      if (navigator.sendBeacon) navigator.sendBeacon(url, new Blob([JSON.stringify(body)], { type: 'application/json' }));
    } catch (error) { /* counting is optional */ }
  }

  async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
    return false;
  }

  // Days a member may press: inside the year, not already picked by someone.
  function pickable(cell) {
    return Boolean(cell && cell.dataset.day && !cell.classList.contains('hc-day--picked'));
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { pickable };
    return;
  }

  document.querySelectorAll('[data-kofi]').forEach(link => {
    link.addEventListener('click', () => {
      beacon('/api/support/event', { event: 'page_kofi', place: link.getAttribute('data-kofi-place') || 'calendar' });
    });
  });

  const form = document.querySelector('[data-hc-pick]');
  const input = form && form.querySelector('input[name="day"]');
  const months = document.querySelector('[data-hc-months]');
  if (form && input && months) {
    let chosen = null;
    months.querySelectorAll('.hc-day').forEach(cell => {
      if (!pickable(cell)) return;
      cell.classList.add('is-pickable');
      cell.tabIndex = 0;
      cell.setAttribute('role', 'button');
      const choose = () => {
        if (chosen) chosen.classList.remove('is-chosen');
        chosen = cell;
        cell.classList.add('is-chosen');
        input.value = cell.dataset.day;
        form.scrollIntoView({ behavior: 'smooth', block: 'center' });
        window.setTimeout(() => form.querySelector('button[type="submit"]').focus({ preventScroll: true }), 400);
      };
      cell.addEventListener('click', choose);
      cell.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          choose();
        }
      });
    });
  }

  document.querySelectorAll('[data-hc-copy]').forEach(button => {
    button.addEventListener('click', async () => {
      const status = button.parentElement && button.parentElement.querySelector('.hc-share__status');
      let ok = false;
      try { ok = await copyText(button.getAttribute('data-hc-copy') || ''); } catch (error) { ok = false; }
      if (status) status.textContent = ok ? 'Copied' : 'Select the link and copy it by hand';
      window.setTimeout(() => { if (status) status.textContent = ''; }, 2500);
    });
  });

  const share = document.querySelector('[data-hc-share]');
  if (share && typeof navigator.share === 'function') {
    share.hidden = false;
    share.addEventListener('click', () => {
      navigator.share({
        title: 'The 2027 OmniTrackr hosting calendar',
        text: share.getAttribute('data-hc-share-text') || '',
        url: share.getAttribute('data-hc-share'),
      }).catch(() => {});
    });
  }
})();
