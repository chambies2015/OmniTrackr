const isLocal = (location.protocol === 'file:' || location.origin === 'null' || location.origin === '');
const API_BASE = isLocal ? 'http://127.0.0.1:8000' : '';

// Auth helpers shared by every dashboard module. They are function declarations,
// not const arrow functions, so code that runs while the bundle is still being
// evaluated (the first library load, the visit-day ping) can call them too.
function getAuthTokenValue() {
  return typeof getToken === 'function' ? getToken() : localStorage.getItem('omnitrackr_token');
}

function hasStoredAuth() {
  return typeof isAuthenticated === 'function'
    ? isAuthenticated()
    : !!getAuthTokenValue() || !!localStorage.getItem('omnitrackr_user');
}

function authFetchOptions(options = {}) {
  const token = getAuthTokenValue();
  const headers = { ...(options.headers || {}) };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return {
    ...options,
    credentials: options.credentials || 'same-origin',
    headers
  };
}

let editingRowId = null;
let editingRowElement = null;
let currentTab = 'movies';
let notificationCountInterval = null;
let dashboardTabVisibilityReady = Promise.resolve();

const LIBRARY_SEARCH_SOURCES = [
  { endpoint: '/movies/', tab: 'movies', label: 'Movie', input: 'movieSearch', status: item => item.watched ? 'Watched' : 'Not watched' },
  { endpoint: '/tv-shows/', tab: 'tv-shows', label: 'TV show', input: 'tvSearch', status: item => item.watched ? 'Watched' : 'Not finished' },
  { endpoint: '/anime/', tab: 'anime', label: 'Anime', input: 'animeSearch', status: item => item.watched ? 'Watched' : 'Not finished' },
  { endpoint: '/video-games/', tab: 'video-games', label: 'Game', input: 'videoGameSearch', status: item => item.played ? 'Played' : 'Not played' },
  { endpoint: '/music/', tab: 'music', label: 'Album', input: 'musicSearch', status: item => item.listened ? 'Listened' : 'Not listened' },
  { endpoint: '/books/', tab: 'books', label: 'Book', input: 'bookSearch', status: item => item.read ? 'Read' : 'Not read' },
  { endpoint: '/manga/', tab: 'manga', label: 'Manga', input: 'mangaSearch', status: item => item.read ? 'Read' : 'Not read' },
  { endpoint: '/podcasts/', tab: 'podcasts', label: 'Podcast', input: 'podcastSearch', status: item => item.listened ? 'Listened' : 'Not listened' },
  { endpoint: '/audiobooks/', tab: 'audiobooks', label: 'Audiobook', input: 'audiobookSearch', status: item => item.listened ? 'Listened' : 'Not finished' },
];
let librarySearchIndex = [];
let librarySearchIndexReady = false;
let librarySearchIndexPromise = null;
let librarySearchRequest = 0;
let librarySearchTimer;
let librarySearchController;
const libraryPages = new Map();
const libraryFilters = new Map();
let libraryBrowseEpoch = 0;
const LIBRARY_PAGE_SIZE = 50;
const dailyDashboardState = { items: [], expanded: false, epoch: 0, openRequest: 0, mutationPending: false, mutationRequest: 0, refreshAfterMutation: false, filter: '', suggestions: [], suggestionsKey: null, suggestionsRequest: 0 };

function libraryPageConfig(category) {
  return {
    movies: ['movieTable', 'movieSort', loadMovies],
    'tv-shows': ['tvShowTable', 'tvSort', loadTVShows],
    anime: ['animeTable', 'animeSort', loadAnime],
    'video-games': ['videoGameTable', 'videoGameSort', loadVideoGames],
    music: ['musicTable', 'musicSort', loadMusic], books: ['bookTable', 'bookSort', loadBooks],
    manga: ['mangaTable', 'mangaSort', loadManga],
    podcasts: ['podcastTable', 'podcastSort', loadPodcasts],
    audiobooks: ['audiobookTable', 'audiobookSort', loadAudiobooks],
  }[category];
}

// The sort a member picks for a shelf is kept in this browser and comes back next visit.
const LIBRARY_SORT_KEY = 'omnitrackr_library_sort';
function rememberedLibrarySorts() {
  try {
    const saved = JSON.parse(localStorage.getItem(LIBRARY_SORT_KEY) || '{}');
    return saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {};
  } catch (_) {
    return {};
  }
}
function restoreLibrarySort(category) {
  const config = libraryPageConfig(category);
  const select = config && document.getElementById(config[1]);
  const wanted = rememberedLibrarySorts()[category];
  if (!select || typeof wanted !== 'string') return;
  if (Array.from(select.options).some(option => option.value === wanted)) select.value = wanted;
}
function rememberLibrarySort(category) {
  const config = libraryPageConfig(category);
  const select = config && document.getElementById(config[1]);
  if (!select) return;
  const saved = rememberedLibrarySorts();
  if (select.value) saved[category] = select.value; else delete saved[category];
  try { localStorage.setItem(LIBRARY_SORT_KEY, JSON.stringify(saved)); } catch (_) { /* this visit still sorts */ }
}
LIBRARY_SEARCH_SOURCES.forEach(source => {
  restoreLibrarySort(source.tab);
  const select = document.getElementById(libraryPageConfig(source.tab)[1]);
  select?.addEventListener('change', () => rememberLibrarySort(source.tab));
});

function getLibraryFilters(category) {
  return libraryFilters.get(category) || { completion: 'all', unrated: false, hasProgress: false };
}

function libraryPageSignature(category) {
  const source = LIBRARY_SEARCH_SOURCES.find(entry => entry.tab === category);
  const [, sortId] = libraryPageConfig(category);
  const filters = getLibraryFilters(category);
  return JSON.stringify([document.getElementById(source.input).value, document.getElementById(sortId).value,
    filters.completion, filters.unrated, filters.hasProgress, filters.tag || '', filters.recommendedBy || '',
    !!filters.onServices]);
}

function renderLibraryFilters(category) {
  const [tableId] = libraryPageConfig(category);
  const host = document.getElementById(`${tableId}Filters`);
  if (!host) return;
  const source = LIBRARY_SEARCH_SOURCES.find(entry => entry.tab === category);
  if (!host.childElementCount) {
    const labels = {
      movies: ['Not watched', 'Watched'], 'tv-shows': ['Not finished', 'Finished'],
      anime: ['Not finished', 'Finished'], 'video-games': ['Not played', 'Played'],
      music: ['Not listened', 'Listened'], books: ['Not read', 'Read'], manga: ['Not read', 'Read'],
      podcasts: ['Not listened', 'Listened'], audiobooks: ['Not finished', 'Listened'],
    }[category];
    const group = document.createElement('div');
    group.className = 'library-filter-completion';
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', 'Completion status');
    for (const [value, label] of [['all', 'All'], ['unfinished', labels[0]], ['finished', labels[1]]]) {
      const button = document.createElement('button');
      button.type = 'button'; button.textContent = label; button.dataset.completion = value;
      button.addEventListener('click', () => applyLibraryFilters(category, { completion: value }));
      group.appendChild(button);
    }
    host.appendChild(group);
    const options = [['unrated', 'Unrated']];
    if (['tv-shows', 'anime', 'books', 'manga', 'podcasts', 'audiobooks'].includes(category)) options.push(['hasProgress', 'Has saved progress']);
    for (const [key, labelText] of options) {
      const label = document.createElement('label');
      label.className = 'library-filter-option';
      const input = document.createElement('input');
      input.type = 'checkbox'; input.dataset.libraryFilter = key;
      input.addEventListener('change', () => {
        applyLibraryFilters(category, { [key]: input.checked });
        renderLibraryFilters(category);
      });
      const text = document.createElement('span'); text.textContent = labelText;
      label.append(input, text); host.appendChild(label);
    }
    const reset = document.createElement('button');
    reset.type = 'button'; reset.className = 'library-filter-reset'; reset.textContent = 'Clear search & filters';
    reset.addEventListener('click', () => applyLibraryFilters(category,
      { completion: 'all', unrated: false, hasProgress: false, tag: '', recommendedBy: '', onServices: false }, { clearSearch: true }));
    host.appendChild(reset);
    const feedback = document.createElement('p');
    feedback.id = `${tableId}FilterStatus`; feedback.className = 'library-filter-status';
    feedback.setAttribute('role', 'status'); host.appendChild(feedback);
  }
  const filters = getLibraryFilters(category);
  host.querySelectorAll('[data-completion]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.completion === filters.completion));
  });
  host.querySelectorAll('[data-library-filter]').forEach(input => { input.checked = filters[input.dataset.libraryFilter]; });
  host.querySelector('.library-filter-reset').disabled = filters.completion === 'all' && !filters.unrated
    && !filters.hasProgress && !filters.tag && !filters.recommendedBy && !filters.onServices && !document.getElementById(source.input).value;
  window.OmniLibraryTags?.renderFilters(category, host);
  window.OmniTitleOrigins?.renderFilters(category, host);
  window.OmniStreaming?.renderFilters(category, host);
  syncLibraryFilterCounts(category);
}

// The shelf summary (home-hero.js) leaves each library's totals on its panel. The
// status chips show them ("Watched 11") while nothing else narrows the view, since
// a search or another filter would make the numbers disagree with the list.
function syncLibraryFilterCounts(category) {
  const config = libraryPageConfig(category);
  const host = config && document.getElementById(`${config[0]}Filters`);
  const panel = host?.closest?.('.library-panel');
  if (!host || !panel) return;
  const source = LIBRARY_SEARCH_SOURCES.find(entry => entry.tab === category);
  const filters = getLibraryFilters(category);
  const total = Number(panel.dataset.shelfTotal);
  const finished = Number(panel.dataset.shelfFinished);
  const narrowed = filters.unrated || filters.hasProgress || !!filters.tag || !!filters.recommendedBy || !!filters.onServices
    || !!document.getElementById(source.input)?.value;
  const known = !narrowed && panel.dataset.shelfTotal !== undefined && Number.isInteger(total) && Number.isInteger(finished)
    && total > 0 && finished >= 0 && finished <= total;
  const counts = { all: total, finished, unfinished: total - finished };
  host.querySelectorAll('[data-completion]').forEach(button => {
    if (known) button.dataset.count = counts[button.dataset.completion].toLocaleString();
    else delete button.dataset.count;
  });
}
window.syncLibraryFilterCounts = syncLibraryFilterCounts;

function applyLibraryFilters(category, changes, { clearSearch = false } = {}) {
  if (!libraryPageConfig(category)) return false;
  if (editingRowId !== null) {
    showNotice('Save or cancel your current edit before changing filters.');
    return false;
  }
  const previous = getLibraryFilters(category);
  const next = { ...previous, ...changes };
  if (!['all', 'unfinished', 'finished'].includes(next.completion)) return false;
  next.unrated = !!next.unrated;
  next.hasProgress = ['tv-shows', 'anime', 'books', 'manga', 'podcasts', 'audiobooks'].includes(category) && !!next.hasProgress;
  // A tag filter (library-tags.js) is only present while one is chosen.
  if (typeof next.tag !== 'string' || !next.tag) delete next.tag;
  // Likewise the "Recommended by" filter (title-origins.js).
  if (typeof next.recommendedBy !== 'string' || !next.recommendedBy) delete next.recommendedBy;
  // "On my services" (streaming.js) is only for films, shows and anime, and only while it's ticked.
  if (!['movies', 'tv-shows', 'anime'].includes(category) || !next.onServices) delete next.onServices;
  const source = LIBRARY_SEARCH_SOURCES.find(entry => entry.tab === category);
  if (clearSearch) document.getElementById(source.input).value = '';
  libraryFilters.set(category, next);
  const oldPage = libraryPages.get(category);
  libraryPages.set(category, { offset: 0, total: 0, signature: libraryPageSignature(category), loadedKey: oldPage?.loadedKey });
  renderLibraryFilters(category);
  libraryPageConfig(category)[2]();
  return true;
}

function resetLibraryBrowsing() {
  libraryBrowseEpoch++;
  libraryFilters.clear();
  window.OmniLibraryTags?.reset();
  window.OmniTitleOrigins?.reset();
  libraryPages.clear();
  for (const source of LIBRARY_SEARCH_SOURCES) {
    const input = document.getElementById(source.input);
    if (input) input.value = '';
    const [tableId, sortId] = libraryPageConfig(source.tab);
    const sort = document.getElementById(sortId);
    if (sort) sort.value = '';
    restoreLibrarySort(source.tab);
    renderLibraryFilters(source.tab);
    const status = document.getElementById(`${tableId}FilterStatus`);
    if (status) status.textContent = '';
  }
}
window.resetLibraryBrowsing = resetLibraryBrowsing;
window.addEventListener('storage', event => {
  if (event.key === null || ['omnitrackr_user', 'omnitrackr_token'].includes(event.key)) resetLibraryBrowsing();
});

function renderLibraryPager(category, page, loading = false, error = '') {
  const [tableId] = libraryPageConfig(category);
  const table = document.getElementById(tableId);
  table.setAttribute('aria-busy', String(loading));
  if (editingRowId === null) {
    table.querySelectorAll('button').forEach(button => { button.disabled = loading; });
  }
  renderLibraryFilters(category);
  const feedback = document.getElementById(`${tableId}FilterStatus`);
  const source = LIBRARY_SEARCH_SOURCES.find(entry => entry.tab === category);
  const filters = getLibraryFilters(category);
  const filtered = filters.completion !== 'all' || filters.unrated || filters.hasProgress || !!filters.tag || !!filters.recommendedBy
    || !!filters.onServices || !!document.getElementById(source.input).value;
  const panel = table.closest?.('.library-panel');
  if (panel) panel.dataset.libraryFiltered = String(filtered);
  if (feedback) feedback.textContent = error || (loading ? 'Loading titles…' : page.total
    ? `${page.total} ${page.total === 1 ? 'title' : 'titles'}${filtered ? (page.total === 1 ? ' matches your view' : ' match your view') : ' in this library'}.`
    : filtered ? 'No titles match. Try another search or clear your filters.'
      : 'Your library is ready for its first title. Use Add anything to get started.');
  if (!loading) renderLibraryEmptyState(table, error ? 'error' : page.total ? 'ready' : filtered ? 'no-match' : 'empty');
  let pager = document.getElementById(`${tableId}Pager`);
  if (!pager) {
    pager = document.createElement('nav');
    pager.id = `${tableId}Pager`;
    pager.className = 'library-pager';
    pager.setAttribute('aria-label', `${category} pages`);
    document.getElementById(tableId).after(pager);
  }
  pager.replaceChildren();
  const status = document.createElement('span');
  status.setAttribute('role', 'status');
  status.textContent = error || (loading ? 'Loading titles…' : page.total
    ? `${page.offset + 1}–${Math.min(page.offset + LIBRARY_PAGE_SIZE, page.total)} of ${page.total}`
    : 'No matching titles');
  pager.appendChild(status);
  for (const [label, delta] of [['Previous', -1], ['Next', 1]]) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'action-btn'; button.textContent = label;
    button.disabled = loading || (delta < 0 ? page.offset === 0 : page.offset + LIBRARY_PAGE_SIZE >= page.total);
    button.addEventListener('click', () => {
      if (editingRowId !== null) { showNotice('Save or cancel your current edit before changing pages.'); return; }
      page.offset = Math.max(0, page.offset + delta * LIBRARY_PAGE_SIZE);
      libraryPageConfig(category)[2]();
    });
    pager.appendChild(button);
  }
}

// A friendly panel in place of an empty table: add a first title, or clear the filters
// that hid everything. It only clicks the library's existing Add and Clear buttons.
function renderLibraryEmptyState(table, state) {
  const panel = table.closest?.('.library-panel');
  if (!panel) return;
  panel.dataset.libraryState = state;
  let box = panel.querySelector('.library-empty');
  if (!box) {
    box = document.createElement('div');
    box.className = 'library-empty';
    box.innerHTML = '<span class="library-empty__art" aria-hidden="true"></span>'
      + '<h3 class="library-empty__title"></h3><p class="library-empty__text"></p>'
      + '<button type="button" class="library-empty__action"></button>'
      + '<a class="library-empty__browse" hidden></a>';
    box.querySelector('button').addEventListener('click', () => {
      if (panel.dataset.libraryState === 'error') {
        panel.querySelector('.library-utility[id^="load"]')?.click();
        return;
      }
      if (panel.dataset.libraryState === 'no-match') {
        panel.querySelector('.library-filter-reset')?.click();
        return;
      }
      const toggle = panel.closest('.library-section')?.querySelector('.library-add-toggle');
      if (!toggle) return;
      if (toggle.getAttribute('aria-expanded') !== 'true') toggle.click();
      toggle.scrollIntoView({ behavior: 'smooth', block: 'start' });
      const field = document.getElementById(toggle.getAttribute('aria-controls'))?.querySelector('input');
      setTimeout(() => field?.focus({ preventScroll: true }), 300);
    });
    panel.querySelector('.library-table-wrap')?.before(box);
  }
  box.hidden = !['empty', 'no-match', 'error'].includes(state);
  if (box.hidden) return;
  const name = (panel.querySelector('.library-heading h2')?.textContent || 'library').trim().toLowerCase();
  const addLabel = panel.closest('.library-section')?.querySelector('.library-add-toggle > span')?.textContent.trim() || 'Add a title';
  const [title, text, action] = state === 'error'
    ? [`Your ${name} didn't load`, 'Nothing is lost. This is usually a dropped connection or a busy server, so give it another go.', 'Try again']
    : state === 'no-match'
      ? ['No titles match', 'Nothing in your view fits that search and these filters. Try another word or clear them.', 'Clear search & filters']
      : [`Your ${name} shelf is empty`, 'Add your first title to rate it, review it and keep track of what comes next.', addLabel];
  box.querySelector('.library-empty__title').textContent = title;
  box.querySelector('.library-empty__text').textContent = text;
  box.querySelector('.library-empty__action').textContent = action;
  // The three newest trackers have browse shelves to start a library from.
  const browse = box.querySelector('.library-empty__browse');
  const shelf = { mangaTable: ['/browse/manga', 'Or browse manga worth starting →'],
    podcastTable: ['/browse/podcasts', 'Or browse podcasts worth subscribing to →'],
    audiobookTable: ['/browse/audiobooks', 'Or browse audiobooks worth the listen →'] }[table.id];
  if (browse) {
    browse.hidden = !(shelf && state === 'empty');
    if (shelf) { browse.href = shelf[0]; browse.textContent = shelf[1]; }
  }
}

async function fetchLibraryPage(url) {
  const parsed = new URL(url, isLocal ? API_BASE : location.origin);
  const category = parsed.pathname.split('/').filter(Boolean)[0];
  const epoch = libraryBrowseEpoch;
  const fingerprint = () => libraryPageSignature(category);
  const signature = fingerprint();
  let page = libraryPages.get(category);
  if (!page || page.signature !== signature) {
    page = { offset: 0, total: 0, signature, loadedKey: page?.loadedKey };
    libraryPages.set(category, page);
  }
  parsed.searchParams.set('offset', String(page.offset));
  parsed.searchParams.set('limit', String(LIBRARY_PAGE_SIZE));
  const filters = getLibraryFilters(category);
  parsed.searchParams.set('completion', filters.completion);
  parsed.searchParams.set('unrated', String(filters.unrated));
  parsed.searchParams.set('has_progress', String(filters.hasProgress));
  if (filters.tag) parsed.searchParams.set('tag', filters.tag);
  if (filters.recommendedBy) parsed.searchParams.set('recommended_by', filters.recommendedBy);
  if (filters.onServices) parsed.searchParams.set('on_services', 'true');
  if (page.focusId) parsed.searchParams.set('focus_id', String(page.focusId));
  renderLibraryPager(category, page, true);
  try {
    const response = await authenticatedFetch(`${API_BASE}/library/page/${category}?${parsed.searchParams}`);
    if (!response.ok) throw new Error('Could not load titles. Use Refresh to try again.');
    const data = await response.json();
    if (epoch !== libraryBrowseEpoch) return { ok: false };
    if (signature !== fingerprint() || libraryPages.get(category) !== page) {
      setTimeout(() => { if (epoch === libraryBrowseEpoch) libraryPageConfig(category)[2](); }, 0);
      return { ok: false };
    }
    page.offset = data.offset; page.total = data.total;
    globalThis.OmniLibraryTags?.remember(category, data.items);
    globalThis.OmniTitleOrigins?.remember(category, data.items);
    rememberLibraryCovers(data.items);
    const loadedKey = JSON.stringify([signature, data.offset]);
    page.browseOnly = page.loadedKey !== undefined && page.loadedKey !== loadedKey
      && Number(parsed.searchParams.get('offset')) === data.offset;
    page.loadedKey = loadedKey;
    renderLibraryPager(category, page);
    return { ok: true, total: data.total, json: async () => data.items };
  } catch (error) {
    if (epoch !== libraryBrowseEpoch) return { ok: false };
    if (signature !== fingerprint() || libraryPages.get(category) !== page) {
      setTimeout(() => { if (epoch === libraryBrowseEpoch) libraryPageConfig(category)[2](); }, 0);
      return { ok: false };
    }
    renderLibraryPager(category, page, false, 'Could not load titles. Use Refresh to try again.');
    return { ok: false };
  }
}

// The library page sends a lighter copy of each stored cover (cover_thumb): a TVmaze
// original is about 320 KB where the 210-pixel copy is about 20 KB, and a 50-title Shelf
// used to pull 5 MB on a phone. Rows still store and open the original; a copy that fails
// to load swaps the original back in.
const libraryCoverThumbs = new Map();
function rememberLibraryCovers(items) {
  if (!Array.isArray(items)) return;
  items.forEach(item => {
    const full = item && (item.poster_url || item.cover_art_url);
    const thumb = item && item.cover_thumb;
    if (typeof full !== 'string' || typeof thumb !== 'string' || !/^https:\/\//.test(thumb)) return;
    if (libraryCoverThumbs.size >= 2000) libraryCoverThumbs.clear();
    libraryCoverThumbs.set(full, thumb);
  });
}
// A book, manga, podcast or audiobook in progress shows where the member stopped and an
// Update button under its title, one tap instead of ••• then Update progress. TV and anime
// rows have their episode buttons there already. progress.js refreshes the line after a save.
function appendLibraryProgress(cell, item, finished) {
  const progress = globalThis.OmniProgress;
  if (!cell || finished || !item || !item.progress || !progress) return;
  const line = document.createElement('div');
  line.className = 'library-progress-row';
  progress.appendSummary(line, item);
  progress.appendAction(line, item);
  const button = line.querySelector('.progress-update');
  if (button) button.textContent = 'Update';
  cell.appendChild(line);
}

function setLibraryCover(img, url) {
  const thumb = libraryCoverThumbs.get(url);
  img.decoding = 'async';
  if (thumb && thumb !== url) {
    img.addEventListener('error', () => { if (img.getAttribute('src') !== url) img.src = url; }, { once: true });
    img.src = thumb;
  } else {
    img.src = url;
  }
}

const posterFetchInProgress = new Set();

// Metadata lookups are repeated on every re-render for items without artwork.
// Remember successful proxy answers (including "not found") for this page load
// so those renders stop spending the OMDb/RAWG/iTunes quotas.
const proxyLookupCache = new Map();
async function cachedProxyFetch(url, options) {
  if (proxyLookupCache.has(url)) {
    return new Response(proxyLookupCache.get(url), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }
  const response = await fetch(url, options);
  if (response.ok) {
    try {
      const body = await response.clone().text();
      if (proxyLookupCache.size >= 500) proxyLookupCache.clear();
      proxyLookupCache.set(url, body);
    } catch (error) {
      // Leave uncached; the caller still reads the original response.
    }
  }
  return response;
}
const posterFetchQueue = new Map();

// Rows without artwork ask OMDb, RAWG, Jikan, iTunes or Open Library for a cover each
// time they are drawn. A found cover is saved to the row, but a title the services
// don't know stayed coverless and was looked up again on every visit: up to 50
// requests per library page, each spending the shared daily OMDb/RAWG quota.
// A row tried on an earlier visit now waits a day before it is tried again. Within
// one visit nothing changes (cachedProxyFetch already answers repeats from memory).
const COVER_TRY_KEY = 'omnitrackr_cover_tries';
const COVER_TRY_MS = 24 * 60 * 60 * 1000;
const COVER_TRY_LIMIT = 3000;
let coverTriesEarlier = null;
const coverTriesNow = {};
let coverTrySaveQueued = false;

// `detail` is whatever else the lookup searches with (year, artist, author), so a
// member who fixes a wrong year or author gets a fresh try straight away.
function coverTryKey(kind, id, title, detail) {
  const key = `${kind}:${id}:${String(title || '').slice(0, 80)}`;
  const extra = String(detail ?? '').slice(0, 60);
  return extra ? `${key}:${extra}` : key;
}

function earlierCoverTries() {
  if (coverTriesEarlier) return coverTriesEarlier;
  coverTriesEarlier = {};
  try {
    const saved = JSON.parse(localStorage.getItem(COVER_TRY_KEY) || '{}');
    const now = Date.now();
    if (saved && typeof saved === 'object' && !Array.isArray(saved)) {
      Object.entries(saved).forEach(([key, at]) => {
        if (typeof at === 'number' && now - at < COVER_TRY_MS) coverTriesEarlier[key] = at;
      });
    }
  } catch (_) { /* storage blocked: every row is simply looked up, as before */ }
  return coverTriesEarlier;
}

function saveCoverTries() {
  coverTrySaveQueued = false;
  const all = { ...earlierCoverTries(), ...coverTriesNow };
  const keys = Object.keys(all);
  if (keys.length > COVER_TRY_LIMIT) {
    keys.sort((a, b) => all[a] - all[b]).slice(0, keys.length - COVER_TRY_LIMIT).forEach(key => { delete all[key]; });
  }
  try { localStorage.setItem(COVER_TRY_KEY, JSON.stringify(all)); } catch (_) { /* this visit still works */ }
}

// True when the row should look for a cover now; false when an earlier visit already tried today.
function shouldLookUpCover(kind, id, title, detail) {
  const key = coverTryKey(kind, id, title, detail);
  if (earlierCoverTries()[key]) return false;
  if (!coverTriesNow[key]) {
    coverTriesNow[key] = Date.now();
    if (!coverTrySaveQueued) {
      coverTrySaveQueued = true;
      setTimeout(saveCoverTries, 0);
    }
  }
  return true;
}

function getPosterConcurrencyLimit() {
  const conn = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
  if (!conn) return 4;
  if (conn.saveData) return 1;
  const et = conn.effectiveType;
  if (et === 'slow-2g' || et === '2g') return 2;
  return 4;
}

let posterSlotsInUse = 0;
let posterSlotLimit = getPosterConcurrencyLimit();
const posterSlotWaiters = [];

function waitForPosterSlot() {
  if (posterSlotsInUse < posterSlotLimit) {
    posterSlotsInUse++;
    return Promise.resolve();
  }
  return new Promise(function (resolve) {
    posterSlotWaiters.push(resolve);
  });
}

function releasePosterSlot() {
  posterSlotsInUse--;
  if (posterSlotWaiters.length > 0) {
    posterSlotsInUse++;
    posterSlotWaiters.shift()();
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// Only http(s) links may reach an href; anything else (javascript:, data:, junk) is dropped.
function safeHttpUrl(value) {
  if (!value) return '';
  try {
    const url = new URL(String(value), window.location.origin);
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : '';
  } catch (error) {
    return '';
  }
}

function normalizeLibrarySearchText(value) {
  return String(value ?? '').trim().toLocaleLowerCase();
}

function invalidateLibrarySearchIndex() {
  librarySearchIndexReady = false;
}

async function refreshLibrarySearchIndex() {
  if (librarySearchIndexReady) return librarySearchIndex;
  if (librarySearchIndexPromise) return librarySearchIndexPromise;
  librarySearchIndexPromise = Promise.all(LIBRARY_SEARCH_SOURCES.map(async source => {
    const response = await authenticatedFetch(`${API_BASE}${source.endpoint}`);
    if (!response.ok) return [];
    const items = await response.json();
    return items.map(item => ({
      id: item.id,
      tab: source.tab,
      label: source.label,
      title: String(item.title || 'Untitled'),
      status: source.status(item),
      haystack: normalizeLibrarySearchText([item.title, item.director, item.author, item.artist, item.genre, item.genres, item.year, item.review].filter(Boolean).join(' ')),
    }));
  })).then(groups => {
    librarySearchIndex = groups.flat();
    librarySearchIndexReady = true;
    return librarySearchIndex;
  }).catch(() => {
    librarySearchIndex = [];
    return librarySearchIndex;
  }).finally(() => {
    librarySearchIndexPromise = null;
  });
  return librarySearchIndexPromise;
}

// Ctrl+K: one box for the member's own library, titles other members track
// (added in one tap through POST /api/titles/<kind>/<slug>/add), Add anything
// for everything else, and the tabs and pages of the site. Recent searches are
// kept in this browser only. Everything is drawn with textContent.
const LIBRARY_RECENT_KEY = 'omnitrackr_recent_library_searches';
const LIBRARY_RECENT_MAX = 5;
const SEARCH_KIND_TABS = { movie: 'movies', tv: 'tv-shows', anime: 'anime', game: 'video-games', album: 'music',
  book: 'books', manga: 'manga', podcast: 'podcasts', audiobook: 'audiobooks' };
const LIBRARY_SEARCH_JUMP_EXTRAS = [
  { label: 'Settings and profile', words: 'settings profile privacy account password email notifications theme', click: 'userDisplay', hint: 'Your account' },
  { label: 'Friends', words: 'friends people invite', click: 'showFriendsSidebar', hint: 'Your friends list' },
  { label: 'Import from another site', words: 'import letterboxd goodreads myanimelist steam trakt switch', href: '/switch', hint: 'Bring your lists over' },
];
let librarySearchSelected = -1;

function libraryRecentSearches() {
  try {
    const list = JSON.parse(localStorage.getItem(LIBRARY_RECENT_KEY) || '[]');
    return Array.isArray(list) ? list.filter(item => typeof item === 'string' && item.trim()).slice(0, LIBRARY_RECENT_MAX) : [];
  } catch (error) {
    return [];
  }
}

function rememberLibrarySearch(query) {
  const text = String(query || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  if (text.length < 2) return;
  const list = [text, ...libraryRecentSearches().filter(item => item.toLowerCase() !== text.toLowerCase())].slice(0, LIBRARY_RECENT_MAX);
  try { localStorage.setItem(LIBRARY_RECENT_KEY, JSON.stringify(list)); } catch (error) { /* storage blocked */ }
}

function closeLibrarySearch() {
  ++librarySearchRequest;
  clearTimeout(librarySearchTimer);
  librarySearchController?.abort();
  librarySearchSelected = -1;
  const input = document.getElementById('librarySearchInput');
  const results = document.getElementById('librarySearchResults');
  if (results) results.setAttribute('hidden', '');
  input?.setAttribute('aria-expanded', 'false');
  input?.removeAttribute('aria-activedescendant');
}

function librarySearchWords(text) {
  return normalizeLibrarySearchText(text).normalize('NFKD').replace(/[̀-ͯ]/g, '').split(/[^\p{L}\p{N}]+/u).filter(Boolean);
}

// Tabs and Explore pages are read from the page itself, so a new tab or menu entry shows up here on its own.
function librarySearchJumps(query) {
  const tokens = librarySearchWords(query);
  if (!tokens.length) return [];
  const jumps = [];
  const seen = new Set();
  document.querySelectorAll('.tabs [data-switch-tab]').forEach(button => {
    if (button.style.display === 'none' || seen.has(button.dataset.switchTab)) return;
    const label = (button.childNodes[0]?.textContent || button.textContent).trim();
    if (!label) return;
    seen.add(button.dataset.switchTab);
    jumps.push({ label, words: label, tab: button.dataset.switchTab, hint: 'Go to this tab' });
  });
  LIBRARY_SEARCH_JUMP_EXTRAS.forEach(extra => jumps.push(extra));
  document.querySelectorAll('.app-explore__panel a[href]').forEach(link => {
    const label = link.textContent.trim();
    const href = link.getAttribute('href');
    if (label && href && !seen.has(href)) {
      seen.add(href);
      jumps.push({ label, words: label, href, hint: 'Explore OmniTrackr' });
    }
  });
  return jumps.filter(jump => {
    const words = librarySearchWords(`${jump.label} ${jump.words || ''}`);
    return tokens.every(token => words.some(word => word.startsWith(token)));
  }).slice(0, 3);
}

function librarySearchOptions() {
  const results = document.getElementById('librarySearchResults');
  return results ? Array.from(results.querySelectorAll('[role="option"]')) : [];
}

function selectLibrarySearchOption(index) {
  const input = document.getElementById('librarySearchInput');
  const options = librarySearchOptions();
  options.forEach(option => option.setAttribute('aria-selected', 'false'));
  if (!options.length) { librarySearchSelected = -1; return; }
  librarySearchSelected = (index + options.length) % options.length;
  const option = options[librarySearchSelected];
  option.setAttribute('aria-selected', 'true');
  option.scrollIntoView({ block: 'nearest' });
  input?.setAttribute('aria-activedescendant', option.id);
}

function librarySearchArt(image, title, symbol) {
  const art = document.createElement('span');
  art.className = 'library-search__art';
  if (image && safeHttpUrl(image)) {
    const img = document.createElement('img');
    img.src = safeHttpUrl(image);
    img.alt = '';
    img.loading = 'lazy';
    img.referrerPolicy = 'no-referrer';
    img.dataset.hideOnError = 'true';
    art.appendChild(img);
  } else {
    art.classList.add('library-search__art--mark');
    art.textContent = symbol || String(title || '?').charAt(0).toUpperCase();
  }
  art.setAttribute('aria-hidden', 'true');
  return art;
}

let librarySearchOptionCount = 0;
function librarySearchOption({ title, meta, action, image, symbol, className, dataset = {} }) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `library-search__result${className ? ` ${className}` : ''}`;
  button.id = `library-search-option-${librarySearchOptionCount++}`;
  button.dataset.action = action;
  Object.entries(dataset).forEach(([key, value]) => { button.dataset[key] = String(value); });
  button.setAttribute('role', 'option');
  button.setAttribute('aria-selected', 'false');
  const copy = document.createElement('span');
  copy.className = 'library-search__result-copy';
  const heading = document.createElement('strong');
  heading.textContent = title;
  copy.appendChild(heading);
  if (meta) {
    const detail = document.createElement('span');
    detail.textContent = meta;
    copy.appendChild(detail);
  }
  button.append(librarySearchArt(image, title, symbol), copy);
  return button;
}

function librarySearchGroup(label, options, extra) {
  const group = document.createElement('div');
  group.className = 'library-search__group';
  group.setAttribute('role', 'group');
  group.setAttribute('aria-label', label);
  const head = document.createElement('div');
  head.className = 'library-search__head';
  const title = document.createElement('p');
  title.className = 'library-search__label';
  title.textContent = label;
  head.appendChild(title);
  if (extra) head.appendChild(extra);
  group.append(head, ...options);
  return group;
}

function librarySearchActionTag(text) {
  const tag = document.createElement('span');
  tag.className = 'library-search__result-action';
  tag.textContent = text;
  return tag;
}

function showLibrarySearchPanel(parts) {
  const input = document.getElementById('librarySearchInput');
  const results = document.getElementById('librarySearchResults');
  if (!input || !results) return;
  results.replaceChildren(...parts.filter(Boolean));
  librarySearchSelected = -1;
  input.removeAttribute('aria-activedescendant');
  results.removeAttribute('hidden');
  input.setAttribute('aria-expanded', 'true');
}

// What an empty box shows: recent searches and what the box can do.
function renderLibrarySearchHome() {
  librarySearchOptionCount = 0;
  const parts = [];
  const recent = libraryRecentSearches();
  if (recent.length) {
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.className = 'library-search__clear';
    clear.dataset.action = 'clear-library-search-recent';
    clear.textContent = 'Clear';
    parts.push(librarySearchGroup('Recent searches', recent.map(query => librarySearchOption({
      title: query, action: 'run-library-search-recent', symbol: '↺', dataset: { searchQuery: query },
    })), clear));
  }
  const tips = document.createElement('p');
  tips.className = 'library-search__tips';
  tips.textContent = 'Search your library, add titles other members track in one tap, or jump to any tab or page.';
  parts.push(tips);
  showLibrarySearchPanel(parts);
}

function renderLibrarySearch(query, items, extras = {}) {
  const needle = normalizeLibrarySearchText(query);
  if (!needle) {
    closeLibrarySearch();
    return;
  }
  librarySearchOptionCount = 0;
  const parts = [];
  if (items.length) {
    parts.push(librarySearchGroup('In your library', items.map(item => {
      const option = librarySearchOption({
        title: item.title, meta: `${item.label} · ${item.status}`, image: item.image, action: 'open-library-search-result',
        dataset: { searchTab: item.tab, searchTitle: item.title, searchId: item.id },
      });
      option.appendChild(librarySearchActionTag('Open'));
      return option;
    })));
  }
  const owned = new Set(items.map(item => `${item.tab}|${normalizeLibrarySearchText(item.title)}`));
  const addable = (extras.titles || []).filter(item => SEARCH_KIND_TABS[item.kind]
    && !owned.has(`${SEARCH_KIND_TABS[item.kind]}|${normalizeLibrarySearchText(item.title)}`)).slice(0, 4);
  if (addable.length) {
    parts.push(librarySearchGroup('Add to your library', addable.map(item => {
      const meta = [item.label, item.year, item.members ? `${item.members} members` : ''].filter(Boolean).join(' · ');
      const option = librarySearchOption({
        title: item.title, meta, image: item.image, action: 'add-library-search-title', className: 'library-search__result--add',
        dataset: { searchKind: item.kind, searchSlug: item.slug, searchTitle: item.title },
      });
      option.appendChild(librarySearchActionTag('＋ Add'));
      return option;
    })));
  }
  const jumps = librarySearchJumps(query);
  if (jumps.length) {
    parts.push(librarySearchGroup('Go to', jumps.map(jump => librarySearchOption({
      title: jump.label, meta: jump.hint, symbol: '→', action: 'open-library-search-jump',
      dataset: jump.tab ? { searchJumpTab: jump.tab } : jump.click ? { searchJumpClick: jump.click } : { searchJumpHref: jump.href },
    }))));
  }
  if (!items.length && !addable.length && !jumps.length) {
    const message = document.createElement('p');
    message.className = 'library-search__message';
    message.textContent = extras.pending ? 'Looking beyond your library…' : `Nothing in your library matches “${query.trim()}” yet.`;
    parts.push(message);
  }
  const everywhere = librarySearchOption({
    title: `Search everywhere for “${query.trim()}”`, meta: 'Add anything looks it up across every format',
    symbol: '＋', action: 'search-library-search-everywhere', className: 'library-search__result--everywhere',
    dataset: { searchQuery: query.trim() },
  });
  parts.push(librarySearchGroup('Something new?', [everywhere]));
  showLibrarySearchPanel(parts);
}

async function handleLibrarySearchInput() {
  const request = ++librarySearchRequest;
  clearTimeout(librarySearchTimer);
  librarySearchController?.abort();
  const input = document.getElementById('librarySearchInput');
  if (!input) return;
  if (!input.value.trim()) {
    renderLibrarySearchHome();
    return;
  }
  const query = input.value;
  const results = document.getElementById('librarySearchResults');
  if (results.hidden || !results.querySelector('.library-search__group')) {
    results.textContent = 'Searching your library…';
    results.removeAttribute('hidden');
    input.setAttribute('aria-expanded', 'true');
  }
  librarySearchTimer = setTimeout(async () => {
    librarySearchController = new AbortController();
    const signal = librarySearchController.signal;
    const current = () => request === librarySearchRequest && input.value === query;
    // Titles other members track come from the public search; a slow or failed answer never holds up the library.
    const wider = query.trim().replace(/[^\p{L}\p{N}]/gu, '').length >= 2
      ? fetch(`/api/search?q=${encodeURIComponent(query.trim().slice(0, 80))}&limit=8`, { signal, headers: { Accept: 'application/json' } })
        .then(response => (response.ok ? response.json() : {})).catch(() => ({}))
      : Promise.resolve({});
    try {
      const response = await authenticatedFetch(`${API_BASE}/library/search?q=${encodeURIComponent(query.trim())}`, { signal });
      if (!response.ok) throw new Error('Search unavailable');
      const items = await response.json();
      if (!current()) return;
      renderLibrarySearch(query, items, { pending: true });
      const extras = await wider;
      if (current()) renderLibrarySearch(query, items, extras || {});
    } catch (error) {
      if (current() && error.name !== 'AbortError') results.textContent = 'Search could not load. Please try again.';
    }
  }, 220);
}

function openLibrarySearchResult(tab, title, id) {
  const source = LIBRARY_SEARCH_SOURCES.find(item => item.tab === tab);
  if (!source) return;
  const globalInput = document.getElementById('librarySearchInput');
  rememberLibrarySearch(globalInput?.value);
  closeLibrarySearch();
  if (globalInput) globalInput.value = '';
  openLibraryItem({ category: tab, title, id });
}

async function addLibrarySearchTitle(button) {
  if (!button || button.disabled) return;
  const { searchKind: kind, searchSlug: slug, searchTitle: title } = button.dataset;
  const tab = SEARCH_KIND_TABS[kind];
  const tag = button.querySelector('.library-search__result-action');
  button.disabled = true;
  if (tag) tag.textContent = 'Adding…';
  try {
    const response = await authenticatedFetch(`${API_BASE}/api/titles/${encodeURIComponent(kind)}/${encodeURIComponent(slug)}/add`, { method: 'POST' });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || 'Could not add it');
    rememberLibrarySearch(document.getElementById('librarySearchInput')?.value);
    invalidateLibrarySearchIndex();
    button.classList.add('is-added');
    if (tag) tag.textContent = data.state === 'existing' ? '✓ Already there' : '✓ Added';
    button.dataset.action = 'open-library-search-result';
    button.dataset.searchTab = tab;
    button.dataset.searchTitle = data.title || title;
    button.disabled = false;
    const config = libraryPageConfig(tab);
    if (config && currentTab === tab) config[2]();
    if (typeof refreshForYou === 'function') refreshForYou();
    showNotice(data.state === 'existing' ? `${data.title || title} is already in your library.` : `Added ${data.title || title} to your library. Pick it again to open it.`, 'success');
    if (data.state !== 'existing') window.OmniStayPosted?.afterSave(tab, data.title || title);
  } catch (error) {
    button.disabled = false;
    if (tag) tag.textContent = 'Try again';
  }
}

function openLibrarySearchJump(button) {
  const { searchJumpTab: tab, searchJumpClick: click, searchJumpHref: href } = button.dataset;
  const input = document.getElementById('librarySearchInput');
  closeLibrarySearch();
  if (input) input.value = '';
  if (tab) navigateLibraryTab(tab);
  else if (click) document.getElementById(click)?.click();
  else if (href && href.startsWith('/')) window.location.assign(href);
}

function searchLibraryEverywhere(query) {
  rememberLibrarySearch(query);
  const input = document.getElementById('librarySearchInput');
  closeLibrarySearch();
  if (input) input.value = '';
  Promise.resolve(openQuickCaptureSearch(query)).catch(() => showNotice('Could not open Add anything. Tap ＋ to search.'));
}

function setupLibrarySearch() {
  const input = document.getElementById('librarySearchInput');
  if (!input) return;
  input.addEventListener('input', handleLibrarySearchInput);
  input.addEventListener('focus', () => {
    handleLibrarySearchInput();
  });
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      input.value = '';
      closeLibrarySearch();
      input.blur();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      selectLibrarySearchOption(librarySearchSelected + (event.key === 'ArrowDown' ? 1 : -1));
    } else if (event.key === 'Enter') {
      const options = librarySearchOptions();
      const target = options[librarySearchSelected] || (input.value.trim() ? options[0] : null);
      if (target) {
        event.preventDefault();
        target.click();
      }
    }
  });
  const results = document.getElementById('librarySearchResults');
  results?.addEventListener('mousemove', event => {
    const option = event.target.closest?.('[role="option"]');
    if (!option) return;
    const index = librarySearchOptions().indexOf(option);
    if (index !== librarySearchSelected) selectLibrarySearchOption(index);
  });
  // Keep focus in the box while picking with the mouse, so the panel doesn't close mid-click.
  results?.addEventListener('mousedown', event => {
    if (event.target.closest?.('button')) event.preventDefault();
  });
  document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      input.focus();
      input.select();
    }
    if (event.key === 'Escape' && document.activeElement !== input) closeLibrarySearch();
  });
  document.addEventListener('click', event => {
    if (!event.target.closest('.library-search')) closeLibrarySearch();
  });
}

// ============================================================================
// Universal quick capture
// ============================================================================

const QUICK_CAPTURE_CATEGORY_ORDER = ['movies', 'tv-shows', 'anime', 'video-games', 'music', 'books', 'manga', 'podcasts', 'audiobooks'];
const QUICK_CAPTURE_CATEGORIES = {
  movies: { label: 'Movies', icon: '🎬', endpoint: query => `/api/proxy/omdb?title=${encodeURIComponent(query)}&type=movie` },
  'tv-shows': { label: 'TV shows', icon: '📺', endpoint: query => `/api/proxy/omdb?title=${encodeURIComponent(query)}&type=series` },
  anime: { label: 'Anime', icon: '🎌', endpoint: query => `/api/proxy/jikan?query=${encodeURIComponent(query)}` },
  'video-games': { label: 'Video games', icon: '🎮', endpoint: query => `/api/proxy/rawg?search=${encodeURIComponent(query)}` },
  music: { label: 'Music', icon: '🎵', endpoint: query => `/api/proxy/itunes?query=${encodeURIComponent(query)}&entity=album` },
  books: { label: 'Books', icon: '📚', endpoint: query => `/api/proxy/openlibrary?query=${encodeURIComponent(query)}` },
  manga: { label: 'Manga', icon: '🗯️', endpoint: query => `/api/proxy/jikan-manga?query=${encodeURIComponent(query)}` },
  podcasts: { label: 'Podcasts', icon: '🎙️', endpoint: query => `/api/proxy/itunes-podcasts?query=${encodeURIComponent(query)}` },
  audiobooks: { label: 'Audiobooks', icon: '🎧', endpoint: query => `/api/proxy/itunes-audiobooks?query=${encodeURIComponent(query)}` },
};
let quickCaptureCategory = 'all';
let quickCaptureResults = [];
let quickCaptureController = null;
let quickCaptureReturnFocus = null;
let quickCaptureSearch = null;
const QUICK_CAPTURE_ADD_FORMS = {
  movies: 'addMovieForm',
  'tv-shows': 'addTVShowForm',
  anime: 'addAnimeForm',
  'video-games': 'addVideoGameForm',
  music: 'addMusicForm',
  books: 'addBookForm',
  manga: 'addMangaForm',
  podcasts: 'addPodcastForm',
  audiobooks: 'addAudiobookForm',
};
// Set while Add anything is showing something shared from another app (see openSharedTitle).
let quickCaptureShare = null;
const QUICK_CAPTURE_TIMEOUT_MS = 15000;
// "Shared from …" names for the apps /share recognises.
const QUICK_CAPTURE_SHARE_SOURCES = {
  imdb: 'IMDb', tmdb: 'TMDB', letterboxd: 'Letterboxd', trakt: 'Trakt', rottentomatoes: 'Rotten Tomatoes',
  justwatch: 'JustWatch', netflix: 'Netflix', primevideo: 'Prime Video', disneyplus: 'Disney+', hulu: 'Hulu',
  max: 'Max', appletv: 'Apple TV', myanimelist: 'MyAnimeList', anilist: 'AniList', crunchyroll: 'Crunchyroll',
  kitsu: 'Kitsu', mangadex: 'MangaDex', steam: 'Steam', rawg: 'RAWG', backloggd: 'Backloggd', igdb: 'IGDB',
  gog: 'GOG', epic: 'Epic Games Store', playstation: 'PlayStation Store', nintendo: 'Nintendo', xbox: 'Xbox',
  spotify: 'Spotify', applemusic: 'Apple Music', applepodcasts: 'Apple Podcasts', applebooks: 'Apple Books',
  youtubemusic: 'YouTube Music', youtube: 'YouTube', bandcamp: 'Bandcamp', deezer: 'Deezer', tidal: 'TIDAL',
  soundcloud: 'SoundCloud', pocketcasts: 'Pocket Casts', overcast: 'Overcast', goodreads: 'Goodreads',
  openlibrary: 'Open Library', storygraph: 'The StoryGraph', audible: 'Audible', amazon: 'Amazon', libby: 'Libby',
};

function resetQuickCaptureSearch() {
  quickCaptureController?.abort();
  quickCaptureController = null;
  quickCaptureSearch = null;
  quickCaptureResults = [];
  document.getElementById('quickCaptureResults')?.replaceChildren();
  const status = document.getElementById('quickCaptureStatus');
  if (status) status.textContent = quickCaptureCategory === 'all'
    ? 'Search every shelf. Results appear as each source responds.'
    : `Search ${QUICK_CAPTURE_CATEGORIES[quickCaptureCategory].label.toLowerCase()}, or continue with manual entry.`;
}

function handleQuickCaptureQueryInput() {
  const query = document.getElementById('quickCaptureQuery')?.value.trim();
  if (quickCaptureSearch && query !== quickCaptureSearch.query) resetQuickCaptureSearch();
}

// Template style="display: none" attributes become CSP classes on the server, so
// element.style.display starts empty; ask the computed style what is showing.
function isElementShown(element) {
  return !!element && !element.hidden && window.getComputedStyle(element).display !== 'none';
}

// @lazy-chunk lazy/quick-capture.js
function showImagePopup(imageUrl, altText) {
  const modal = document.getElementById('imagePopupModal');
  const img = document.getElementById('popupImage');
  if (modal && img) {
    img.src = imageUrl;
    img.alt = altText || 'Enlarged image';
    modal.style.display = 'flex';
    document.body.style.overflow = 'hidden';
  }
}

function closeImagePopup() {
  const modal = document.getElementById('imagePopupModal');
  if (modal) {
    modal.style.display = 'none';
    document.body.style.overflow = '';
  }
}

const REVIEW_PREVIEW_LEN = 60;
const PUBLIC_REVIEW_MIN_CHARS = 80;
const SEARCH_READY_REVIEW_MIN_CHARS = 240;
const SEARCH_READY_REVIEW_MIN_WORDS = 35;
// Matches text_limits.REVIEW_MAX on the server. A review saved before the limit can be
// edited and shortened, but not made longer.
const REVIEW_MAX_CHARS = 20000;

function getReviewCellContent(review, title, subtitle) {
  if (!review || !String(review).trim()) return '';
  const safeTitle = escapeHtml(title);
  const safeSubtitle = escapeHtml(subtitle || '');
  const preview = String(review).length > REVIEW_PREVIEW_LEN ? String(review).slice(0, REVIEW_PREVIEW_LEN).trim() + '\u2026' : String(review);
  const safePreview = escapeHtml(preview);
  const safeReview = escapeHtml(review);
  return `<span class="review-cell-preview" title="${safePreview}">${safePreview}</span><button type="button" class="action-btn review-view-btn" data-action="open-review-modal">View review</button><span class="review-cell-full" hidden data-review="${safeReview}" data-title="${safeTitle}" data-subtitle="${safeSubtitle}"></span>`;
}

function openReviewModal(btn) {
  const cell = btn.closest('td');
  if (!cell) return;
  const fullEl = cell.querySelector('.review-cell-full');
  const title = fullEl ? fullEl.getAttribute('data-title') || '' : '';
  const subtitle = fullEl ? fullEl.getAttribute('data-subtitle') || '' : '';
  const reviewRaw = fullEl ? fullEl.getAttribute('data-review') || '' : '';
  const review = document.createElement('div');
  review.textContent = reviewRaw;
  const modal = document.getElementById('reviewModal');
  const titleEl = document.getElementById('reviewModalTitle');
  const subtitleEl = document.getElementById('reviewModalSubtitle');
  const bodyEl = document.getElementById('reviewModalBody');
  if (modal && titleEl && subtitleEl && bodyEl) {
    titleEl.textContent = title;
    subtitleEl.textContent = subtitle;
    subtitleEl.style.display = subtitle ? '' : 'none';
    bodyEl.replaceChildren(review);
    modal.style.display = 'flex';
    document.body.style.overflow = 'hidden';
  }
}

function closeReviewModal() {
  const modal = document.getElementById('reviewModal');
  if (modal) {
    modal.style.display = 'none';
    document.body.style.overflow = '';
  }
}

// Shown in place of the quality hint once a review nears the length limit.
function getReviewLengthMessage(reviewText, savedLength = 0) {
  const length = String(reviewText || '').length;
  if (length < REVIEW_MAX_CHARS * 0.9) return '';
  const count = `${length.toLocaleString('en-US')} of ${REVIEW_MAX_CHARS.toLocaleString('en-US')} characters`;
  if (length <= REVIEW_MAX_CHARS) return count;
  if (savedLength > REVIEW_MAX_CHARS && length <= savedLength) {
    return `${count} - this review was saved before the limit, so you can edit or shorten it but not add to it`;
  }
  return `${count} - shorten the review to save it`;
}

function getReviewQualityMessage(reviewText, savedLength = 0) {
  const lengthMessage = getReviewLengthMessage(reviewText, savedLength);
  if (lengthMessage) return lengthMessage;
  const text = String(reviewText || '').trim();
  const length = text.length;
  const wordCount = (text.match(/[\w'-]+/gu) || []).length;
  const thoughtCount = (text.match(/[.!?…](?:\s|$)/gu) || []).length;
  if (length < PUBLIC_REVIEW_MIN_CHARS) {
    return `${length}/${PUBLIC_REVIEW_MIN_CHARS} characters - add context for the community feed`;
  }
  if (length < SEARCH_READY_REVIEW_MIN_CHARS) {
    return `Community-ready · ${length}/${SEARCH_READY_REVIEW_MIN_CHARS} characters toward search-ready`;
  }
  if (wordCount < SEARCH_READY_REVIEW_MIN_WORDS) {
    return `Community-ready · ${wordCount}/${SEARCH_READY_REVIEW_MIN_WORDS} words toward search-ready`;
  }
  if (thoughtCount < 2 && wordCount < 55) {
    return 'Community-ready · add a second complete thought for search-ready';
  }
  return 'Search-ready baseline met · automated safety checks apply when published';
}

function reviewQualityHintHtml(inputId) {
  return `<p class="review-quality-hint"><span class="review-quality-count" data-review-counter-for="${escapeHtml(inputId)}">0/${PUBLIC_REVIEW_MIN_CHARS} characters - add context for the community feed</span>. To be shown in search, a public review needs 240+ characters and 35+ words, in complete sentences with varied wording and no links or contact details. <a href="/review-guidelines" target="_blank" rel="noopener noreferrer">Review guide</a></p>`;
}

function setupReviewQualityCounter(textarea) {
  if (!textarea || !textarea.id || textarea.dataset.reviewCounterBound === 'true') return;
  textarea.dataset.reviewCounterBound = 'true';
  // What the entry held when editing began; a longer review saved before the limit may stay that long.
  const savedLength = textarea.value.length;
  const updateCounter = () => {
    const counter = document.querySelector(`[data-review-counter-for="${textarea.id}"]`);
    if (!counter) return;
    const length = textarea.value.trim().length;
    const over = textarea.value.length > Math.max(REVIEW_MAX_CHARS, savedLength);
    counter.textContent = getReviewQualityMessage(textarea.value, savedLength);
    counter.classList.toggle('is-ready', length >= SEARCH_READY_REVIEW_MIN_CHARS && !over);
    counter.classList.toggle('is-over', over);
  };
  textarea.addEventListener('input', updateCounter);
  // form.reset() does not fire "input"; refresh once the reset has cleared the value.
  textarea.form?.addEventListener('reset', () => setTimeout(updateCounter, 0));
  updateCounter();
}

function setupReviewQualityCounters(root = document) {
  root.querySelectorAll('[data-review-quality-input]').forEach(setupReviewQualityCounter);
}

function getTabButton(tabName) {
  return Array.from(document.querySelectorAll('.tab')).find((tab) => tab.dataset.switchTab === tabName);
}

function handleImageFallback(event) {
  const image = event.target;
  if (!(image instanceof HTMLImageElement)) return;
  if (image.dataset.hideOnError === 'true') {
    image.style.display = 'none';
    return;
  }
  if (!image.dataset.fallbackSrc) return;
  if (image.src.endsWith(image.dataset.fallbackSrc)) return;
  image.src = image.dataset.fallbackSrc;
}

function handleDelegatedClick(event) {
  const stopTarget = event.target.closest('[data-stop-propagation]');
  if (stopTarget) {
    event.stopPropagation();
  }

  const target = event.target.closest('[data-click-target], [data-switch-tab], [data-toggle-collapsible], [data-toggle-accordion], [data-screenshot-src], [data-action], [data-close-on-backdrop]');
  if (!target) return;

  if (target.dataset.closeOnBackdrop && event.target === target) {
    const closeHandlers = {
      screenshot: () => closeScreenshotModal(event),
      review: closeReviewModal,
      'quick-capture': closeQuickCapture,
      'custom-tab-manager': closeCustomTabManager,
      'completion-ritual': closeCompletionRitual,
      'collection-picker': closeCollectionPicker,
      'friend-request': closeFriendRequestModal,
      'collection-studio': closeCollectionStudio
    };
    closeHandlers[target.dataset.closeOnBackdrop]?.();
    return;
  }

  if (target.dataset.clickTarget) {
    document.getElementById(target.dataset.clickTarget)?.click();
    return;
  }

  if (target.dataset.switchTab) {
    navigateLibraryTab(target.dataset.switchTab);
    return;
  }

  if (target.dataset.toggleCollapsible) {
    toggleCollapsible(target.dataset.toggleCollapsible);
    return;
  }

  if (target.dataset.toggleAccordion) {
    toggleAccordion(target.dataset.toggleAccordion);
    return;
  }

  if (target.dataset.screenshotSrc) {
    openScreenshotModal(target.dataset.screenshotSrc, target.dataset.screenshotAlt || '');
    return;
  }

  const actionHandlers = {
    'open-review-modal': () => openReviewModal(target),
    'open-quick-capture': openQuickCapture,
    'close-quick-capture': closeQuickCapture,
    'select-quick-capture-category': () => selectQuickCaptureCategory(target.dataset.quickCategory),
    'retry-quick-capture-source': () => retryQuickCaptureCategory(target.dataset.quickCategory),
    'choose-quick-capture-result': () => applyQuickCaptureResult(Number(target.dataset.quickResultIndex)),
    'add-quick-capture-result': () => addQuickCaptureResult(Number(target.dataset.quickResultIndex)),
    'quick-capture-manual': openQuickCaptureManual,
    'open-friend-profile': () => openFriendProfile(Number(target.dataset.friendId)),
    'unfriend-user': () => unfriendUser(Number(target.dataset.friendId)),
    'accept-friend-request': () => acceptFriendRequest(Number(target.dataset.requestId)),
    'deny-friend-request': () => denyFriendRequest(Number(target.dataset.requestId)),
    'dismiss-notification': () => dismissNotification(Number(target.dataset.notificationId)),
    'edit-custom-tab-item': () => editCustomTabItem(Number(target.dataset.tabId), Number(target.dataset.itemId)),
    'delete-custom-tab-item': () => deleteCustomTabItem(Number(target.dataset.tabId), Number(target.dataset.itemId)),
    'edit-custom-tab': () => openEditCustomTab(Number(target.dataset.tabId)),
    'delete-custom-tab': () => deleteCustomTab(Number(target.dataset.tabId)),
    'remove-custom-tab-field': () => target.closest(`.custom-tab-field-${target.dataset.fieldId}`)?.remove(),
    'show-custom-tab-manager': showCustomTabManager,
    'close-account-modal': closeAccountModal,
    'reset-profile-picture': resetProfilePicture,
    'close-friend-request-modal': closeFriendRequestModal,
    'close-image-popup': closeImagePopup,
    'close-review-modal': closeReviewModal,
    'close-friend-profile': closeFriendProfile,
    'close-custom-tab-manager': closeCustomTabManager,
    'show-create-custom-tab-form': showCreateCustomTabForm,
    'add-custom-tab-field': () => addCustomTabField(),
    'cancel-create-custom-tab': cancelCreateCustomTab,
    'close-music-search-modal': closeMusicSearchModal,
    'close-book-search-modal': closeBookSearchModal,
    'close-manga-search-modal': closeMangaSearchModal,
    'close-podcast-search-modal': closePodcastSearchModal,
    'close-audiobook-search-modal': closeAudiobookSearchModal,
    'close-screenshot-modal': () => closeScreenshotModal(event),
    'export-data-dashboard': exportData,
    'download-library-export': () => downloadLibraryExport(target),
    'apply-library-import': applyLibraryImport,
    'confirm-library-import': confirmLibraryImport,
    'cancel-library-import': cancelLibraryImport,
    'download-import-template': downloadImportTemplate,
    'launchpad-add-item': openLaunchpadQuickCapture,
    'launchpad-choose-category': () => openLaunchpadQuickCapture(target.dataset.launchpadCategory),
    'launchpad-open-insights': openLaunchpadInsights,
    'launchpad-dismiss': dismissLibraryLaunchpad,
    'launchpad-import': openLaunchpadImport,
    'launchpad-add-friend': openLaunchpadAddFriend,
    'share-friend-invite': () => shareFriendInvite(target),
    'launchpad-weekly-email': () => enableLaunchpadWeeklyEmail(target),
    'dismiss-return-deck': dismissReturnDeck,
    'open-return-deck-item': () => openReturnDeckItem(Number(target.dataset.returnDeckIndex)),
    'pulse-open-item': () => openDashboardItem(target),
    'activity-open-library': () => switchTab(target.dataset.pulseTab),
    'toggle-next-up': toggleNextUpQueue,
    'open-todays-pick': openTodaysPick,
    'open-library-search-result': () => openLibrarySearchResult(target.dataset.searchTab, target.dataset.searchTitle, Number(target.dataset.searchId)),
    'add-library-search-title': () => addLibrarySearchTitle(target),
    'open-library-search-jump': () => openLibrarySearchJump(target),
    'search-library-search-everywhere': () => searchLibraryEverywhere(target.dataset.searchQuery),
    'run-library-search-recent': () => {
      const input = document.getElementById('librarySearchInput');
      if (!input) return;
      input.value = target.dataset.searchQuery || '';
      input.focus();
      handleLibrarySearchInput();
    },
    'clear-library-search-recent': () => {
      try { localStorage.removeItem(LIBRARY_RECENT_KEY); } catch (error) { /* storage blocked */ }
      renderLibrarySearchHome();
      document.getElementById('librarySearchInput')?.focus();
    },
    'try-another-pick': tryAnotherPick,
    'add-next-up': () => addToNextUp(target.dataset.nextUpCategory, Number(target.dataset.nextUpItemId)),
    'move-next-up': () => moveNextUp(Number(target.dataset.nextUpId), Number(target.dataset.nextUpPosition)),
    'remove-next-up': () => removeNextUp(Number(target.dataset.nextUpId)),
    'finish-next-up': () => finishNextUp(Number(target.dataset.nextUpId)),
    'clear-finished-next-up': clearFinishedNextUp,
    'start-next-up': () => startNextUp(Number(target.dataset.nextUpId)),
    'unstart-next-up': () => unstartNextUp(Number(target.dataset.nextUpId)),
    'filter-next-up': () => filterNextUp(target.dataset.nextUpFilter || ''),
    'add-next-up-suggestion': () => addToNextUp(target.dataset.nextUpCategory, Number(target.dataset.nextUpItemId)),
    'begin-completion-ritual': () => openCompletionMoment(target.dataset.completionCategory, Number(target.dataset.completionItemId)),
    'close-completion-ritual': closeCompletionRitual,
    'save-completion-ritual': saveCompletionRitual,
    'activity-older-week': () => changeActivityWeek(1),
    'activity-newer-week': () => changeActivityWeek(-1),
    'activity-load-more': () => loadActivityTimeline(false),
    'delete-activity': () => deleteActivityEntry(Number(target.dataset.activityId)),
    'activity-diary-older': () => changeActivityDiaryMonth(-1),
    'activity-diary-newer': () => changeActivityDiaryMonth(1),
    'activity-diary-today': () => changeActivityDiaryMonth(0),
    'activity-diary-day': () => selectActivityDiaryDay(target.dataset.diaryDate),
    'activity-diary-log-again': () => logActivityDiaryAgain(target.dataset.diaryCategory, Number(target.dataset.diaryItemId)),
    'copy-recommendation-link': () => copyRecommendationLink(target.dataset.sharePath, target.dataset.standing),
    'recommend-me-save': () => submitRecommendMe(null),
    'recommend-me-toggle': () => toggleRecommendMe(),
    'recommend-me-renew': () => renewRecommendMe(),
    'recommend-me-share': () => shareRecommendMe(),
    'close-recommendation-request': () => closeRecommendationRequest(Number(target.dataset.requestId)),
    'invite-recommendation-friend': () => inviteRecommendationFriend(Number(target.dataset.requestId)),
    'triage-recommendation': () => triageRecommendation(Number(target.dataset.submissionId), target.dataset.triageAction),
    'open-recommendation-postcards': () => switchTab('recommendations'),
    'tasteprint-refresh': () => loadTasteprint(true),
    'tasteprint-download': downloadTasteprint,
    'tasteprint-copy': copyTasteprintText,
    'time-spent-download': downloadTimeSpent,
    'open-collection-picker': () => openCollectionPicker(target.dataset.collectionCategory, Number(target.dataset.collectionItemId), target.dataset.collectionItemTitle),
    'close-collection-picker': closeCollectionPicker,
    'open-collection-studio': () => openCollectionStudio(Number(target.dataset.collectionId)),
    'close-collection-studio': closeCollectionStudio,
    'add-to-collection': () => addToCollection(Number(target.dataset.collectionId)),
    'move-collection-item': () => moveCollectionItem(Number(target.dataset.collectionId), Number(target.dataset.collectionItemId), Number(target.dataset.collectionPosition)),
    'remove-collection-item': () => removeCollectionItem(Number(target.dataset.collectionId), Number(target.dataset.collectionItemId)),
    'edit-collection-note': () => editCollectionItemNote(Number(target.dataset.collectionId), Number(target.dataset.collectionItemId)),
    'compose-collection-intro': () => composeCollectionIntro(),
    'delete-collection': () => deleteCollection(Number(target.dataset.collectionId)),
    'collection-starter': () => applyCollectionStarter(target),
    'show-register-form': () => showRegisterForm(),
    'show-login-form': () => showLoginForm()
  };
  actionHandlers[target.dataset.action]?.();
}

function handleDelegatedSubmit(event) {
  const form = event.target.closest('[data-submit-action]');
  if (!form) return;

  const submitHandlers = {
    'search-quick-capture': searchQuickCapture,
    'change-username': changeUsername,
    'change-email': changeEmail,
    'change-password': changePassword,
    'update-privacy-settings': updatePrivacySettings,
    'update-tab-visibility': updateTabVisibility,
    'deactivate-account': deactivateAccount,
    'sign-out-others': signOutOthers,
    'send-friend-request': sendFriendRequest,
    'create-collection': createCollection,
    'save-collection-studio': saveCollectionStudio,
    'create-activity': createActivityEntry,
    'create-recommendation-request': createRecommendationRequest,
    'recommend-me-save': submitRecommendMe,
    'respond-recommendation': respondToRecommendation,
    'preview-library-import': previewLibraryImport
  };
  submitHandlers[form.dataset.submitAction]?.(event);
}

function handleDelegatedChange(event) {
  const target = event.target.closest('[data-change-action]');
  if (!target) return;

  const changeHandlers = {
    'pick-category': () => { todaysPickOffset = 0; refreshTodaysPick(); },
    'profile-picture-select': handleProfilePictureSelect,
    'activity-category': populateActivityItems,
    'activity-filter': () => loadActivityTimeline(true),
    'tasteprint-category': () => loadTasteprint(true),
    'tasteprint-display': renderTasteprintCard,
    'tasteprint-insight': updateTasteprintSelection,
    'import-studio-file': inspectImportStudioFile,
    'import-studio-options': resetImportStudioPreview
  };
  changeHandlers[target.dataset.changeAction]?.(event);
}

document.addEventListener('click', handleDelegatedClick);
document.addEventListener('submit', handleDelegatedSubmit);
document.addEventListener('change', handleDelegatedChange);
const FRIEND_FILTERS = new Set(['Movies', 'TVShows', 'Anime', 'VideoGames', 'Music', 'Books', 'Manga', 'Podcasts', 'Audiobooks']);
document.addEventListener('input', event => {
  if (event.target.id === 'quickCaptureQuery') handleQuickCaptureQueryInput();
  const friendFilter = event.target.dataset?.friendFilter;
  if (FRIEND_FILTERS.has(friendFilter)) window[`filterFriend${friendFilter}`]();
});
document.addEventListener('error', handleImageFallback, true);

function applyDataFillWidths(root = document) {
  root.querySelectorAll('[data-fill-width]').forEach((element) => {
    const rawValue = Number(element.dataset.fillWidth);
    const width = Number.isFinite(rawValue) ? Math.max(0, Math.min(100, rawValue)) : 0;
    element.style.width = `${width}%`;
  });
}

document.addEventListener('keydown', function(event) {
  const active = document.activeElement;
  const isTyping = active && (active.matches('input, textarea, select') || active.isContentEditable);
  if (event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey && !isTyping) {
    event.preventDefault();
    openQuickCapture();
    return;
  }
  if (event.key === 'Escape') {
    const quickCapture = document.getElementById('quickCaptureModal');
    if (isElementShown(quickCapture)) {
      closeQuickCapture();
      return;
    }
    const imageModal = document.getElementById('imagePopupModal');
    if (isElementShown(imageModal)) {
      closeImagePopup();
      return;
    }
    const reviewModal = document.getElementById('reviewModal');
    if (isElementShown(reviewModal)) {
      closeReviewModal();
      return;
    }
    closeTopmostModalOverlay(event);
  }
});

// Escape closes any other open dialog through its own close control, so each
// modal keeps its own cleanup logic (account, friends, collections, search...).
function closeTopmostModalOverlay(event) {
  const open = Array.from(document.querySelectorAll('.modal-overlay')).filter(isElementShown);
  const overlay = open[open.length - 1];
  const closer = overlay?.querySelector('[data-action^="close-"]');
  if (!closer) return;
  event.preventDefault();
  closer.click();
}


// Cover picker cards (book, album, manga, podcast and audiobook lookups) are divs with a click
// handler; this makes them reachable and usable from the keyboard as well.
function makeSearchResultPickable(item) {
  if (!item) return;
  item.tabIndex = 0;
  item.setAttribute('role', 'button');
  item.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    item.click();
  });
}
