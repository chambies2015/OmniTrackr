/*
 * Small progressive-enhancement layer for the anonymous homepage.
 *
 * The private dashboard script is intentionally not loaded on public responses,
 * so this file owns only landing-page interactions. Keeping it separate reduces
 * transfer size and prevents anonymous visitors from receiving dashboard code.
 */
(function () {
  // Sign-up and log-in buttons open the form card in a pop-up instead of scrolling
  // past the whole page to it. The card is moved (not copied) so auth.js keeps
  // working on the same elements, and goes back to its section when the pop-up closes.
  var authHome = null;

  function authDialog() {
    var dialog = document.getElementById('authDialog');
    return dialog && typeof dialog.showModal === 'function' ? dialog : null;
  }

  function openAuthDialog() {
    var dialog = authDialog();
    var slot = dialog && dialog.querySelector('[data-auth-dialog-slot]');
    var card = document.querySelector('.lp-auth__card');
    if (!dialog || !slot || !card) return false;
    if (dialog.open) {
      focusAuthCard(card);
      return true;
    }
    if (!authHome) authHome = {parent: card.parentNode, next: card.nextSibling};
    slot.appendChild(card);
    try {
      dialog.showModal();
    } catch (error) {
      returnAuthCard();
      return false;
    }
    document.body.style.overflow = 'hidden';
    drawAuthSide();
    watchAuthCard(card);
    focusAuthCard(card);
    return true;
  }

  // Sign-up pass (Dec 11 2026): beside the sign-up form, a panel with what the account
  // gets you and a few covers. A visitor who saved titles sees their own covers and how
  // many will move in. It shows for the sign-up form and its code step, not for log in.
  var sideMode = '';

  function shown(id) {
    var el = document.getElementById(id);
    return !!(el && el.style && el.style.display === 'block');
  }

  function savedTitles() {
    var api = window.OmniGuestList;
    try {
      var list = api && typeof api.read === 'function' ? api.read() : [];
      return Array.isArray(list) ? list : [];
    } catch (error) {
      return [];
    }
  }

  function wallCovers(saved) {
    if (saved.length) {
      var mine = saved.slice(-6).reverse().map(function (item) { return {image: item.image || '', title: item.title || ''}; });
      while (mine.length < 6) mine.push({empty: true});
      return mine;
    }
    if (typeof document.querySelectorAll !== 'function') return [];
    var seen = {};
    var covers = [];
    Array.prototype.forEach.call(document.querySelectorAll('.lp-stage__poster img, .lp-quick__art'), function (img) {
      var src = img.getAttribute('src') || '';
      if (covers.length >= 6 || seen[src] || !/^(https?:\/\/|\/)/.test(src)) return;
      seen[src] = true;
      covers.push({image: src, title: ''});
    });
    return covers;
  }

  function fillWall(wall, covers) {
    while (wall.firstChild) wall.removeChild(wall.firstChild);
    covers.forEach(function (cover) {
      var tile = document.createElement('span');
      tile.className = 'lp-auth-side__cover';
      if (cover.empty) {
        tile.className += ' is-empty';
      } else if (/^(https?:\/\/|\/)/.test(cover.image)) {
        var img = document.createElement('img');
        img.src = cover.image;
        img.alt = '';
        img.width = 120;
        img.height = 180;
        img.decoding = 'async';
        img.referrerPolicy = 'no-referrer';
        tile.appendChild(img);
      } else {
        tile.className += ' is-letter';
        tile.textContent = (cover.title || '?').trim().charAt(0).toUpperCase();
      }
      wall.appendChild(tile);
    });
    wall.hidden = !covers.length;
  }

  function drawAuthSide() {
    var dialog = authDialog();
    var side = dialog && typeof dialog.querySelector === 'function' ? dialog.querySelector('[data-auth-side]') : null;
    if (!side || typeof document.createElement !== 'function') return;
    var mode = shown('registerForm') ? 'signup' : (shown('verifySentPanel') && sideMode ? 'inbox' : '');
    sideMode = mode;
    side.hidden = !mode;
    dialog.setAttribute('data-side', mode || 'off');
    if (!mode) return;
    var saved = savedTitles();
    side.setAttribute('data-saved', String(saved.length));
    var eyebrow = side.querySelector('[data-auth-side-eyebrow]');
    var title = side.querySelector('[data-auth-side-title]');
    var wall = side.querySelector('[data-auth-side-wall]');
    if (eyebrow) eyebrow.textContent = saved.length ? 'Your list so far' : 'Free media tracker';
    if (title) {
      var count = saved.length === 1 ? '1 title' : saved.length + ' titles';
      title.textContent = mode === 'inbox'
        ? (saved.length ? count + ' saved. Type the code and they move in.' : 'One code from your email and your library is open.')
        : (saved.length ? count + ' saved, with room for everything else' : 'Everything you watch, play and read, in one library');
    }
    if (wall) fillWall(wall, wallCovers(saved));
  }

  var cardWatch = null;
  function watchAuthCard(card) {
    if (cardWatch || typeof window.MutationObserver !== 'function') return;
    var frame = 0;
    cardWatch = new window.MutationObserver(function () {
      if (frame) return;
      frame = typeof window.requestAnimationFrame === 'function'
        ? window.requestAnimationFrame(function () { frame = 0; drawAuthSide(); })
        : (drawAuthSide(), 0);
    });
    cardWatch.observe(card, {attributes: true, attributeFilter: ['style'], subtree: true});
  }

  // Where the cursor starts when the pop-up opens or changes form. With a mouse and
  // keyboard: the first box, ready to type. On a touch screen: the title, so the
  // keyboard doesn't cover the Google button before anyone has chosen how to sign up.
  function focusAuthCard(card) {
    if (typeof card.querySelectorAll !== 'function') return;
    var finePointer = typeof window.matchMedia === 'function' && window.matchMedia('(hover: hover) and (pointer: fine)').matches;
    var target = null;
    if (finePointer) {
      var boxes = card.querySelectorAll('input:not([type="checkbox"])');
      for (var i = 0; i < boxes.length && !target; i += 1) {
        if (boxes[i].offsetParent !== null && !boxes[i].value) target = boxes[i];
      }
    }
    if (!target) target = card.querySelector('#authTitle');
    if (target && typeof target.focus === 'function') {
      try { target.focus({preventScroll: true}); } catch (error) { target.focus(); }
    }
  }

  function returnAuthCard() {
    if (cardWatch) {
      cardWatch.disconnect();
      cardWatch = null;
    }
    sideMode = '';
    var card = document.querySelector('.lp-auth__card');
    if (authHome && card && card.parentNode !== authHome.parent) authHome.parent.insertBefore(card, authHome.next);
    document.body.style.overflow = '';
  }

  function closeAuthDialog() {
    var dialog = authDialog();
    if (dialog && dialog.open) dialog.close();
  }

  var dialogElement = authDialog();
  if (dialogElement) {
    dialogElement.addEventListener('close', returnAuthCard);
    // A click on the dimmed backdrop lands on the dialog itself.
    dialogElement.addEventListener('click', function (event) {
      if (event.target === dialogElement) closeAuthDialog();
    });
  }
  window.OmniAuthDialog = {open: openAuthDialog, close: closeAuthDialog};

  function report(event) {
    if (typeof window.reportFunnelEvent === 'function') window.reportFunnelEvent(event);
  }

  function showForm(action) {
    if (action === 'show-register-form' && typeof window.showRegisterForm === 'function') {
      window.showRegisterForm();
    }
    if (action === 'show-login-form' && typeof window.showLoginForm === 'function') {
      window.showLoginForm();
    }
  }

  function openPreview(source, alt) {
    const modal = document.getElementById('screenshotModal');
    const image = document.getElementById('screenshotModalImage');
    const caption = document.getElementById('screenshotModalCaption');
    if (!modal || !image || !caption || !source) return;

    image.src = source;
    image.alt = alt || 'OmniTrackr dashboard preview';
    caption.textContent = alt || 'OmniTrackr dashboard preview';
    modal.classList.add('show');
    document.body.style.overflow = 'hidden';
  }

  function closePreview() {
    const modal = document.getElementById('screenshotModal');
    if (!modal) return;
    modal.classList.remove('show');
    document.body.style.overflow = '';
  }

  document.addEventListener('click', function (event) {
    const action = event.target.closest('[data-action]');
    if (action) {
      const actionName = action.dataset.action;
      if (actionName === 'show-register-form' || actionName === 'show-login-form') {
        event.preventDefault();
        if (action.hasAttribute && action.hasAttribute('data-hero-signup')) report('hero_signup_clicked');
        if (action.hasAttribute && action.hasAttribute('data-home-cta')) report('home_cta_clicked');
        showForm(actionName);
        return;
      }
      if (actionName === 'close-auth-dialog') {
        event.preventDefault();
        closeAuthDialog();
        return;
      }
      if (actionName === 'close-screenshot-modal') {
        event.preventDefault();
        closePreview();
        return;
      }
    }

    if (event.target.closest('a[data-hero-signup]')) report('hero_signup_clicked');
    if (event.target.closest('a[data-home-cta]')) report('home_cta_clicked');
    if (event.target.closest('[data-home-tool]')) report('home_tool_opened');
    if (event.target.closest('.lp-quick__pick')) report('home_hero_pick');

    // "Sign up and import": remember the import intent the way /?start=import does,
    // then open the sign-up pop-up here instead of reloading the page.
    var importLink = event.target.closest('a[data-home-import]');
    if (importLink) {
      report('home_import_clicked');
      try {
        sessionStorage.setItem('omnitrackr_demo_start', JSON.stringify({source: 'import', created_at: Date.now()}));
      } catch (error) {
        return; // No storage: follow the link, which sets the intent on load.
      }
      if (typeof window.showRegisterForm === 'function') {
        event.preventDefault();
        window.showRegisterForm();
      }
      return;
    }

    // Show/Hide password buttons are handled by auth.js, which every sign-in form loads.
    if (event.target.closest('[data-password-toggle]')) return;

    const preview = event.target.closest('[data-screenshot-src]');
    if (preview) {
      event.preventDefault();
      openPreview(preview.dataset.screenshotSrc, preview.dataset.screenshotAlt);
      return;
    }

    const faqQuestion = event.target.closest('.faq-question');
    if (faqQuestion) {
      const item = faqQuestion.closest('.faq-item');
      if (item) {
        const expanded = item.classList.toggle('active');
        faqQuestion.setAttribute('aria-expanded', String(expanded));
      }
    }
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') closePreview();
  });
  // Look inside: tabs over real screens. Arrow keys move between tabs (WAI-ARIA tabs pattern).
  var canQuery = typeof document.querySelector === 'function';
  var tour = canQuery ? document.querySelector('[data-tour]') : null;
  if (tour) {
    var tabs = Array.prototype.slice.call(tour.querySelectorAll('[data-tour-tab]'));
    var tourReported = false;
    function selectTab(tab, focus) {
      tabs.forEach(function (other) {
        var selected = other === tab;
        other.setAttribute('aria-selected', String(selected));
        other.tabIndex = selected ? 0 : -1;
        var panel = document.getElementById(other.getAttribute('aria-controls'));
        if (!panel) return;
        panel.hidden = !selected;
        if (selected) {
          panel.classList.remove('is-entering');
          void panel.offsetWidth; // restart the fade
          panel.classList.add('is-entering');
        }
      });
      if (focus) tab.focus();
      if (typeof tab.scrollIntoView === 'function' && tab.parentNode.scrollWidth > tab.parentNode.clientWidth) {
        tab.scrollIntoView({block: 'nearest', inline: 'center'});
      }
      if (!tourReported) {
        tourReported = true;
        report('home_tour_opened');
      }
    }
    tabs.forEach(function (tab, index) {
      tab.addEventListener('click', function () { selectTab(tab, false); });
      tab.addEventListener('keydown', function (event) {
        var next = null;
        if (event.key === 'ArrowRight') next = tabs[(index + 1) % tabs.length];
        if (event.key === 'ArrowLeft') next = tabs[(index - 1 + tabs.length) % tabs.length];
        if (event.key === 'Home') next = tabs[0];
        if (event.key === 'End') next = tabs[tabs.length - 1];
        if (next) {
          event.preventDefault();
          selectTab(next, true);
        }
      });
    });
  }

  // Binge calculator demo: series + hours a day -> days and a finish date, worked out here.
  var binge = canQuery ? document.querySelector('[data-binge-demo]') : null;
  if (binge) {
    var select = binge.querySelector('select');
    var paces = Array.prototype.slice.call(binge.querySelectorAll('[data-hours]'));
    var bingeReported = false;
    function hoursText(minutes) {
      var whole = Math.round(minutes);
      var hours = Math.floor(whole / 60);
      var mins = whole % 60;
      return hours.toLocaleString('en-US') + ' hours' + (mins && hours < 100 ? ' ' + mins + ' min' : '');
    }
    function updateBinge(fromVisitor) {
      var option = select && select.options[select.selectedIndex];
      if (!option) return;
      var pace = paces.filter(function (b) { return b.getAttribute('aria-pressed') === 'true'; })[0];
      var hoursPerDay = pace ? Number(pace.getAttribute('data-hours')) : 2;
      var minutes = Number(option.getAttribute('data-minutes'));
      var episodes = Number(option.getAttribute('data-episodes'));
      var days = Math.ceil(minutes / (hoursPerDay * 60));
      var finish = new Date();
      finish.setDate(finish.getDate() + days - 1);
      binge.querySelector('[data-binge-days]').textContent = days.toLocaleString('en-US');
      binge.querySelector('[data-binge-days-word]').textContent = days === 1 ? 'day' : 'days';
      binge.querySelector('[data-binge-detail]').textContent = episodes.toLocaleString('en-US') + ' episodes, about ' + hoursText(minutes) + ' in all.';
      var finishLine = binge.querySelector('[data-binge-finish]');
      finishLine.textContent = '';
      finishLine.appendChild(document.createTextNode('Start today and you finish on '));
      var when = document.createElement('strong');
      when.textContent = finish.toLocaleDateString('en-US', days > 300 ? {month: 'long', day: 'numeric', year: 'numeric'} : {weekday: 'long', month: 'long', day: 'numeric'});
      finishLine.appendChild(when);
      finishLine.appendChild(document.createTextNode('.'));
      finishLine.hidden = false;
      var link = binge.querySelector('[data-binge-link]');
      // Only a guide slug goes into the link (the options are written by the server).
      if (link && /^[a-z0-9-]{1,80}$/.test(option.value)) link.setAttribute('href', '/binge-calculator/' + encodeURIComponent(option.value));
      if (fromVisitor && !bingeReported) {
        bingeReported = true;
        report('home_binge_demo_used');
      }
    }
    if (select) select.addEventListener('change', function () { updateBinge(true); });
    paces.forEach(function (button) {
      button.addEventListener('click', function () {
        paces.forEach(function (other) { other.setAttribute('aria-pressed', String(other === button)); });
        updateBinge(true);
      });
    });
    updateBinge(false);
  }
  // Phones (Nov 28 2026): long runs of cards scroll sideways instead of stacking
  // (public-landing.css, max-width 640px). A thin bar under each run shows how far
  // along you are. While a run scrolls it also takes keyboard focus, so arrow keys
  // reach cards that have no link of their own.
  var RAILS = '.lp-tour, .lp-tools__grid, .lp-reads__grid, .lp-voices__list, .lp-import__list';
  var railMedia = typeof window.matchMedia === 'function' ? window.matchMedia('(max-width: 640px)') : null;
  if (railMedia && typeof document.querySelectorAll === 'function' && typeof document.createElement === 'function') {
    var rails = Array.prototype.slice.call(document.querySelectorAll(RAILS)).map(function (list) {
      var bar = document.createElement('div');
      bar.className = 'lp-railbar';
      bar.setAttribute('aria-hidden', 'true');
      bar.hidden = true;
      var thumb = document.createElement('i');
      bar.appendChild(thumb);
      list.insertAdjacentElement('afterend', bar);
      return {list: list, bar: bar, thumb: thumb, focusable: false};
    });
    var drawRail = function (rail) {
      var list = rail.list;
      var scrolls = railMedia.matches && list.scrollWidth > list.clientWidth + 4;
      rail.bar.hidden = !scrolls;
      if (scrolls !== rail.focusable) {
        rail.focusable = scrolls;
        if (scrolls) {
          list.setAttribute('tabindex', '0');
          var section = list.closest('section');
          var heading = section && section.querySelector('h2');
          if (heading && !list.hasAttribute('aria-label')) {
            if (list.tagName !== 'UL' && list.tagName !== 'OL') list.setAttribute('role', 'group');
            list.setAttribute('aria-label', heading.textContent.replace(/\s+/g, ' ').trim());
            list.setAttribute('data-rail-label', '');
          }
        } else {
          list.removeAttribute('tabindex');
          if (list.hasAttribute('data-rail-label')) {
            list.removeAttribute('aria-label');
            list.removeAttribute('data-rail-label');
            if (list.getAttribute('role') === 'group') list.removeAttribute('role');
          }
        }
      }
      if (!scrolls) return;
      var shown = list.clientWidth / list.scrollWidth;
      var along = list.scrollLeft / Math.max(1, list.scrollWidth - list.clientWidth);
      rail.thumb.style.width = (shown * 100).toFixed(2) + '%';
      rail.thumb.style.left = (along * (1 - shown) * 100).toFixed(2) + '%';
    };
    var railFrame = 0;
    var drawRails = function () {
      railFrame = 0;
      rails.forEach(drawRail);
    };
    var queueRails = function () {
      if (railFrame) return;
      railFrame = typeof window.requestAnimationFrame === 'function' ? window.requestAnimationFrame(drawRails) : (drawRails(), 0);
    };
    rails.forEach(function (rail) {
      rail.list.addEventListener('scroll', function () { drawRail(rail); }, {passive: true});
    });
    window.addEventListener('resize', queueRails);
    if (typeof railMedia.addEventListener === 'function') railMedia.addEventListener('change', queueRails);
    // Sections further down skip layout until they come near (content-visibility), so
    // each run is measured when it scrolls into view rather than all of them at load.
    if (typeof window.IntersectionObserver === 'function') {
      var railWatch = new window.IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          rails.forEach(function (rail) { if (rail.list === entry.target) drawRail(rail); });
        });
      }, {rootMargin: '200px 0px'});
      rails.forEach(function (rail) { railWatch.observe(rail.list); });
    } else {
      queueRails();
    }
  }

  // On a computer the hero's quick picks keep to one row (public-landing.css); picks that
  // wrap onto the hidden second row are taken out of the tab order and the screen reader.
  function fitQuickPicks() {
    var list = document.querySelector('.lp-quick__list');
    if (!list) return;
    var items = Array.prototype.slice.call(list.children || []);
    var desktop = typeof window.matchMedia === 'function' && window.matchMedia('(min-width: 901px)').matches;
    var top = items.length ? items[0].offsetTop : 0;
    items.forEach(function (item) {
      var hide = desktop && item.offsetTop > top + 4 && item.getClientRects().length > 0;
      var button = item.querySelector('button');
      if (hide) {
        item.setAttribute('data-overflow', '');
        item.setAttribute('aria-hidden', 'true');
        if (button) button.tabIndex = -1;
      } else if (item.hasAttribute('data-overflow')) {
        item.removeAttribute('data-overflow');
        item.removeAttribute('aria-hidden');
        if (button) button.removeAttribute('tabindex');
      }
    });
  }
  if (typeof window.addEventListener === 'function' && typeof document.querySelector === 'function') {
    fitQuickPicks();
    var quickFrame = 0;
    window.addEventListener('resize', function () {
      if (quickFrame || typeof window.requestAnimationFrame !== 'function') return;
      quickFrame = window.requestAnimationFrame(function () { quickFrame = 0; fitQuickPicks(); });
    });
    if (document.fonts && document.fonts.ready && typeof document.fonts.ready.then === 'function') document.fonts.ready.then(fitQuickPicks);
  }

  // The hero's poster wall loads lazily (guest_picks._stage_poster), so a phone first
  // fetches the three or four covers it shows. Once the page has loaded, the other covers
  // in the wall the screen uses are asked for too, so a cover drifting in later is already
  // there instead of arriving as an empty tile. With reduced motion nothing drifts, so the
  // covers out of view are never needed.
  function warmStage() {
    var stage = document.querySelector('.lp-stage');
    if (!stage) return;
    var still = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (still) return;
    Array.prototype.forEach.call(stage.querySelectorAll('img[loading="lazy"]'), function (img) {
      // Copies in a hidden wall (the columns on a phone, the rows on a computer) have no box.
      if (img.getClientRects().length) img.loading = 'eager';
    });
  }
  if (typeof window.addEventListener === 'function' && typeof document.querySelector === 'function') {
    var afterLoad = function () {
      if (typeof window.requestIdleCallback === 'function') window.requestIdleCallback(warmStage, {timeout: 2000});
      else window.setTimeout(warmStage, 200);
    };
    if (document.readyState === 'complete') afterLoad();
    else window.addEventListener('load', afterLoad);
  }
})();
