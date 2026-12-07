// /roadmap: counts presses on the Ko-fi button (an anonymous daily counter) and stops a vote form from
// being sent twice by a double tap. The page works without it.
(function () {
  'use strict';
  document.querySelectorAll('[data-kofi]').forEach(link => {
    link.addEventListener('click', () => {
      try {
        const body = JSON.stringify({ event: 'page_kofi', place: link.getAttribute('data-kofi-place') || 'roadmap' });
        if (navigator.sendBeacon) navigator.sendBeacon('/api/support/event', new Blob([body], { type: 'application/json' }));
      } catch (error) { /* counting is optional */ }
    });
  });
  document.querySelectorAll('.rm-form, .rm-suggest__form').forEach(form => {
    form.addEventListener('submit', () => {
      const button = form.querySelector('button[type="submit"]');
      if (button) window.setTimeout(() => { button.disabled = true; }, 0);
    });
  });
}());
