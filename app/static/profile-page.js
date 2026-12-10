// Public profiles (/u/<username>): section tabs, the phone join bar for visitors, sign-up clicks, favorites filter.
(function () {
  'use strict';

  function report(event) {
    try {
      if (navigator.sendBeacon && typeof Blob === 'function') {
        navigator.sendBeacon('/api/funnel', new Blob([JSON.stringify({ event })], { type: 'application/json' }));
      }
    } catch (error) { /* analytics only */ }
  }

  // ---------- "On this page" tabs: sit under the sticky header, mark the section in view ----------
  function setupTabs() {
    const tabs = document.querySelector('.profile-tabs');
    if (!tabs) return;
    const header = document.querySelector('.site-header');
    const place = () => {
      const height = header ? Math.round(header.getBoundingClientRect().height) : 0;
      document.documentElement.style.setProperty('--title-tabs-top', `${height}px`);
    };
    place();
    window.addEventListener('resize', place);
    if (typeof IntersectionObserver !== 'function') return;
    const links = new Map();
    tabs.querySelectorAll('a[href^="#"]').forEach(link => {
      const heading = document.getElementById(link.getAttribute('href').slice(1));
      const section = heading && (heading.closest('section') || heading);
      if (section) links.set(section, link);
    });
    const visible = new Set();
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => (entry.isIntersecting ? visible.add(entry.target) : visible.delete(entry.target)));
      let current = null;
      links.forEach((link, section) => { if (!current && visible.has(section)) current = link; });
      links.forEach(link => {
        if (link === current) {
          link.setAttribute('aria-current', 'true');
          const strip = link.parentElement;
          if (strip.scrollWidth > strip.clientWidth) strip.scrollTo({ left: link.offsetLeft - 16, behavior: 'smooth' });
        } else {
          link.removeAttribute('aria-current');
        }
      });
    }, { rootMargin: '-35% 0px -55% 0px' });
    links.forEach((link, section) => observer.observe(section));
  }

  // ---------- Phone join bar: shows once the header buttons scroll away, hides at the closing card ----------
  function setupJoinbar() {
    const bar = document.querySelector('[data-profile-joinbar]');
    if (!bar || typeof IntersectionObserver !== 'function') return;
    const actions = document.querySelector('.profile-hero__actions');
    const closing = document.querySelector('.profile-cta');
    const seen = new Map();
    const update = () => {
      const show = seen.get(actions) === false && seen.get(closing) !== true;
      bar.classList.toggle('is-shown', show);
      document.body.classList.toggle('profile-page--joinbar', show);
    };
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => seen.set(entry.target, entry.isIntersecting));
      update();
    });
    [actions, closing].forEach(node => { if (node) observer.observe(node); });
  }

  // ---------- Favorites filter: show one format at a time ----------
  function setupFilter() {
    const group = document.querySelector('[data-profile-filter]');
    const grid = group && group.parentElement.querySelector('.profile-poster-grid');
    if (!grid) return;
    const buttons = Array.from(group.querySelectorAll('button[data-filter]'));
    group.addEventListener('click', event => {
      const button = event.target.closest && event.target.closest('button[data-filter]');
      if (!button) return;
      const format = button.dataset.filter;
      buttons.forEach(other => other.setAttribute('aria-pressed', String(other === button)));
      grid.querySelectorAll('.profile-poster').forEach(card => {
        card.hidden = Boolean(format) && card.dataset.format !== format;
      });
    });
    group.hidden = false;
  }

  // ---------- Follow button for signed-in visitors ----------
  async function toggleFollow(button) {
    if (button.disabled) return;
    const id = button.dataset.follow;
    const name = button.dataset.followName || 'them';
    const following = button.getAttribute('aria-pressed') === 'true';
    const status = document.querySelector('[data-follow-status]');
    const say = text => { if (status) status.textContent = text; };
    button.disabled = true;
    say('');
    try {
      const response = await fetch(`/api/follows/${encodeURIComponent(id)}`, {
        method: following ? 'DELETE' : 'POST', credentials: 'same-origin', headers: { Accept: 'application/json' },
      });
      if (response.status === 401) {
        window.location.href = '/#login';
        return;
      }
      let data = {};
      try { data = await response.json(); } catch (error) { data = {}; }
      if (!response.ok) {
        say(typeof data.detail === 'string' ? data.detail : 'Something went wrong. Please try again.');
        return;
      }
      const now = Boolean(data.following);
      button.setAttribute('aria-pressed', String(now));
      button.textContent = now ? 'Following' : 'Follow';
      button.classList.toggle('site-btn--primary', !now);
      button.classList.toggle('site-btn--ghost', now);
      const count = document.querySelector('[data-follower-count]');
      if (count && typeof data.followers === 'number') count.textContent = data.followers.toLocaleString();
      say(now ? `You're following ${name}. Their public reviews, collections and diary show up in your Following feed.`
        : `You stopped following ${name}.`);
    } catch (error) {
      say('Could not reach OmniTrackr. Check your connection and try again.');
    } finally {
      button.disabled = false;
    }
  }

  if (typeof document === 'undefined') return;
  document.addEventListener('click', event => {
    const link = event.target.closest && event.target.closest('[data-profile-join]');
    if (link) report('profile_signup_clicked');
    if (event.target.closest && event.target.closest('[data-profile-recommend]')) report('recommend_profile_clicked');
    const follow = event.target.closest && event.target.closest('button[data-follow]');
    if (follow) toggleFollow(follow);
  });
  const start = () => { setupTabs(); setupJoinbar(); setupFilter(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
