// @lazy-chunk lazy/postcards.js
function switchTab(tabName) {
  if (tabName !== 'statistics') {
    const tabButton = getTabButton(tabName);
    if (tabButton && tabButton.style.display === 'none') {
      return;
    }
  }

  window.OmniProgress?.navigate();
  if (document.body?.dataset) document.body.dataset.activeTab = tabName;
  document.querySelectorAll('.tab').forEach(tab => tab.classList.remove('active'));
  const targetTab = getTabButton(tabName);
  if (targetTab) {
    targetTab.classList.add('active');
  }

  document.querySelectorAll('.tab-content').forEach(content => content.classList.remove('active'));
  const tabContent = document.getElementById(`${tabName}-tab`);
  if (tabContent) {
    tabContent.classList.add('active');
  }

  const statsContent = document.getElementById('statsContent');
  if (statsContent) {
    if (tabName === 'statistics') {
    } else {
      statsContent.style.display = 'none';
    }
  }

  currentTab = tabName;

  if (tabName === 'movies') {
    return loadMovies();
  } else if (tabName === 'tv-shows') {
    return loadTVShows();
  } else if (tabName === 'anime') {
    return loadAnime();
  } else if (tabName === 'video-games') {
    return loadVideoGames();
  } else if (tabName === 'music') {
    return loadMusic();
  } else if (tabName === 'books') {
    return loadBooks();
  } else if (tabName === 'manga') {
    return loadManga();
  } else if (tabName === 'podcasts') {
    return loadPodcasts();
  } else if (tabName === 'audiobooks') {
    return loadAudiobooks();
  } else if (tabName === 'friends-feed') {
    window.OmniFriendFeed?.load();
    window.OmniTitleOrigins?.loadRecommenders();
    window.OmniFollowing?.load();
    window.OmniPeople?.open();
  } else if (tabName === 'activity') {
    loadActivityJournal();
  } else if (tabName === 'for-you') {
    window.OmniPicks?.load();
  } else if (tabName === 'recommendations') {
    loadRecommendationPostcards();
  } else if (tabName === 'collections') {
    return loadCollections();
  } else if (tabName === 'rankings') {
    window.OmniRankings?.load();
  } else if (tabName === 'statistics') {
    loadStatistics();
  }
}

function disableOtherRowButtons(currentRow, tableId) {
  enhanceLibraryCards(tableId);
  const buttons = document.querySelectorAll(`#${tableId} button.action-btn`);
  buttons.forEach(btn => {
    const btnRow = btn.closest('tr');
    if (!btnRow.isSameNode(currentRow)) {
      btn.disabled = true;
    }
  });
}

function enableAllRowButtons(tableId) {
  const buttons = document.querySelectorAll(`#${tableId} button.action-btn`);
  buttons.forEach(btn => {
    btn.disabled = false;
  });
}

// Dark mode toggle
document.getElementById('toggleMode').addEventListener('click', () => {
  document.body.classList.toggle('dark-mode');
  const btn = document.getElementById('toggleMode');
  btn.textContent = document.body.classList.contains('dark-mode') ? 'Light Mode' : 'Night Mode';
});

// Movie functions
let isLoadingMovies = false;

async function loadMovies() {
  // Prevent duplicate simultaneous loads
  if (isLoadingMovies) {
    return;
  }

  isLoadingMovies = true;

  try {
    const search = document.getElementById('movieSearch').value;
    const sortVal = document.getElementById('movieSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/movies/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const movies = await res.json();
      const tbody = document.querySelector('#movieTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('movieCount');
      if (countElem) countElem.textContent = `${res.total} Movie${res.total === 1 ? '' : 's'}`;
      movies.forEach((movie) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td id="movie-poster-${movie.id}"></td>
          <td>${escapeHtml(movie.title ?? '')}</td>
          <td>${escapeHtml(movie.director ?? '')}</td>
          <td>${movie.year ?? ''}</td>
          <td>${movie.rating !== null && movie.rating !== undefined ? parseFloat(movie.rating).toFixed(1) + '/10' : ''}</td>
          <td><span class="watched-icon ${movie.watched ? 'watched' : 'unwatched'}">${movie.watched ? '✓' : '✗'}</span></td>
          <td class="review-cell">${getReviewCellContent(movie.review, movie.title, [movie.director, movie.year].filter(Boolean).join(' \u2022 '))}</td>
          <td><a href="https://www.imdb.com/find?q=${encodeURIComponent(movie.title)}" target="_blank">Search</a></td>
          <td><span class="watched-icon ${movie.review_public ? 'watched' : 'unwatched'}">${movie.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-movie-btn" data-movie-id="${movie.id}" data-movie-title="${escapeHtml(movie.title)}" data-movie-director="${escapeHtml(movie.director ?? '')}" data-movie-year="${movie.year ?? ''}" data-movie-rating="${movie.rating ?? ''}" data-movie-watched="${movie.watched}" data-movie-review="${escapeHtml(movie.review || '')}" data-movie-review-public="${movie.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="movies" data-next-up-item-id="${movie.id}">Next up</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="movies" data-collection-item-id="${movie.id}" data-collection-item-title="${escapeHtml(movie.title)}">Collect</button>
            ${movie.watched ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="movies" data-completion-item-id="${movie.id}">Reflect</button>` : ''}
            <button class="action-btn delete-movie-btn" data-movie-id="${movie.id}">Delete</button>
          </td>
        `;
        tbody.appendChild(tr);

        // Display cached poster or fetch new one
        if (movie.poster_url) {
          displayMoviePoster(movie.id, movie.poster_url, movie.title);
        } else if (shouldLookUpCover('movies', movie.id, movie.title, movie.year)) {
          // API keys are now proxied through backend
          fetchMoviePoster(movie.id, movie.title, movie.year);
        }
      });
    }
  } finally {
    isLoadingMovies = false;
  }
}

function displayMoviePoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`movie-poster-${id}`);
  if (cell && posterUrl) {
    let altText = 'Movie poster';
    if (title) {
      altText = `${title} movie poster`;
    } else {
      const row = cell.closest('tr');
      if (row && row.cells[1]) {
        altText = `${row.cells[1].textContent} movie poster`;
      }
    }
    const img = document.createElement('img');
    setLibraryCover(img, posterUrl);
    img.alt = altText;
    img.style.width = '60px';
    img.style.maxHeight = '90px';
    img.style.objectFit = 'cover';
    img.style.borderRadius = '4px';
    img.loading = 'lazy';
    img.onclick = () => showImagePopup(posterUrl, altText);
    cell.innerHTML = '';
    cell.appendChild(img);
  }
}

async function fetchMoviePoster(id, title, year) {
  // Create unique key for deduplication
  const cacheKey = `movie-${title}-${year}`;

  // Check if already fetching this poster
  if (posterFetchInProgress.has(cacheKey)) {
    // Wait for existing fetch to complete
    const existingPromise = posterFetchQueue.get(cacheKey);
    if (existingPromise) {
      try {
        const result = await existingPromise;
        if (result && result.posterUrl) {
          displayMoviePoster(id, result.posterUrl, title);
        }
      } catch (err) {
        // Ignore errors from other fetch
      }
    }
    return;
  }

  await waitForPosterSlot();
  posterFetchInProgress.add(cacheKey);

  try {
    const proxyUrl = `${API_BASE}/api/proxy/omdb?title=${encodeURIComponent(title)}&year=${encodeURIComponent(year)}`;
    
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 30000);
    
    let res;
    try {
      res = await cachedProxyFetch(proxyUrl, {
        signal: controller.signal,
        headers: {
          'Accept': 'application/json'
        }
      });
      clearTimeout(timeoutId);
    } catch (fetchError) {
      clearTimeout(timeoutId);
      if (fetchError.name === 'AbortError') {
        console.warn(`OMDB API request timeout for "${title}". This may be due to network issues or VPN blocking.`);
      } else {
        console.warn(`Network error fetching poster for "${title}":`, fetchError.message);
      }
      return;
    }

    if (!res.ok) {
      if (res.status === 429) {
        console.warn('OMDB API rate limit reached. Posters will be fetched later.');
        return;
      }
      if (res.status === 503) {
        console.warn('OMDB API not configured on server.');
        return;
      }
      if (res.status === 504) {
        console.warn(`OMDB API timeout for "${title}". This may be due to network issues or VPN blocking.`);
        return;
      }
      if (res.status >= 500) {
        console.warn(`OMDB API server error (${res.status}) for "${title}". This may be due to network issues.`);
        return;
      }
      return;
    }

    let data;
    try {
      data = await res.json();
    } catch (jsonError) {
      console.warn(`Failed to parse OMDB API response for "${title}":`, jsonError);
      return;
    }

    if (data.Error) {
      console.warn(`OMDB API error for "${title}": ${data.Error}`);
      return;
    }

    if (data && data.Poster && data.Poster !== 'N/A') {
      // OMDb looked up the member's own title (and year), so its poster is theirs; OMDb's
      // spelling of the title is never saved over what the member typed.
      await saveMoviePosterUrl(id, data.Poster);
      displayMoviePoster(id, data.Poster, title);

      const result = { posterUrl: data.Poster };
      posterFetchQueue.set(cacheKey, Promise.resolve(result));
      return result;
    }
  } catch (err) {
    console.error('Error fetching movie poster:', err);
    posterFetchQueue.set(cacheKey, Promise.resolve(null));
  } finally {
    releasePosterSlot();
    setTimeout(() => {
      posterFetchInProgress.delete(cacheKey);
      posterFetchQueue.delete(cacheKey);
    }, 1000);
  }
}

async function saveMoviePosterUrl(id, posterUrl) {
  try {
    const updateData = { poster_url: posterUrl };
    await authenticatedFetch(`${API_BASE}/movies/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updateData),
    });
  } catch (err) {
    console.error('Error saving poster URL:', err);
  }
}

async function deleteMovie(id) {
  if (!confirm('Are you sure you want to delete this movie?')) return;
  const res = await authenticatedFetch(`${API_BASE}/movies/${id}`, { method: 'DELETE' });
  if (res.ok) loadMovies();
}

window.enableMovieEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.movieId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  // Read data from dataset (browsers handle this securely)
  const title = btn.dataset.movieTitle || '';
  const director = btn.dataset.movieDirector || '';
  const year = btn.dataset.movieYear || '';
  const ratingVal = btn.dataset.movieRating || '';
  const watched = btn.dataset.movieWatched === 'true';
  const review = btn.dataset.movieReview || '';
  const reviewPublic = btn.dataset.movieReviewPublic === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-movie-title" value="${escapeHtml(title)}">`;
  row.cells[2].innerHTML = `<input type="text" id="edit-movie-director" value="${escapeHtml(director)}">`;
  row.cells[3].innerHTML = `<input type="number" id="edit-movie-year" value="${escapeHtml(year)}">`;
  row.cells[4].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-movie-rating" value="${escapeHtml(ratingVal)}">`;
  row.cells[5].innerHTML = `<input type="checkbox" id="edit-movie-watched" ${watched ? 'checked' : ''}>`;
  row.cells[6].innerHTML = `<textarea id="edit-movie-review" class="review-textarea" data-review-quality-input>${escapeHtml(review)}</textarea>${reviewQualityHintHtml('edit-movie-review')}`;
  const movieReviewTextarea = document.getElementById('edit-movie-review');
  if (movieReviewTextarea) {
    movieReviewTextarea.style.height = 'auto';
    movieReviewTextarea.style.height = Math.max(60, movieReviewTextarea.scrollHeight) + 'px';
    movieReviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(movieReviewTextarea);
  }
  row.cells[8].innerHTML = `<input type="checkbox" id="edit-movie-review-public" ${reviewPublic ? 'checked' : ''}>`;
  row.cells[9].innerHTML = `
    <button class="action-btn save-movie-btn" data-movie-id="${id}" data-was-complete="${watched}" data-completion-category="movies">Save</button>
    <button class="action-btn cancel-movie-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'movieTable');
};

window.saveMovieEdit = async function (btn) {
  const id = parseInt(btn.dataset.movieId, 10);
  if (editingRowId !== id) return;
  const updated = {
    title: document.getElementById('edit-movie-title').value,
    director: document.getElementById('edit-movie-director').value,
    year: parseInt(document.getElementById('edit-movie-year').value, 10),
    watched: document.getElementById('edit-movie-watched').checked,
  };
  const ratingVal = document.getElementById('edit-movie-rating').value;
  updated.rating = ratingVal === '' ? null : parseFloat(ratingVal);
  const reviewVal = document.getElementById('edit-movie-review') ? document.getElementById('edit-movie-review').value : '';
  if (reviewVal !== undefined) updated.review = reviewVal;
  const reviewPublicEl = document.getElementById('edit-movie-review-public');
  if (reviewPublicEl) updated.review_public = reviewPublicEl.checked;
  const res = await authenticatedFetch(`${API_BASE}/movies/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updated),
  });
  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && updated.watched) openCompletionMoment('movies', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('movieTable');
    loadMovies();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelMovieEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('movieTable');
  loadMovies();
};

// A rejected inline edit keeps the row open; say why instead of doing nothing.
async function showLibrarySaveError(res) {
  const body = await res.json().catch(() => ({}));
  const detail = apiErrorText(body, '');
  showNotice(detail ? `Could not save changes. ${detail}` : 'Could not save changes. Check the fields and try again.');
}

// TV Show functions
let isLoadingTVShows = false;

async function loadTVShows() {
  // Prevent duplicate simultaneous loads
  if (isLoadingTVShows) {
    return;
  }

  isLoadingTVShows = true;

  try {
    const search = document.getElementById('tvSearch').value;
    const sortVal = document.getElementById('tvSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/tv-shows/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const tvShows = await res.json();
      const tbody = document.querySelector('#tvShowTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('tvShowCount');
      if (countElem) countElem.textContent = `${res.total} TV Show${res.total === 1 ? '' : 's'}`;
      tvShows.forEach((tvShow) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td id="tv-poster-${tvShow.id}"></td>
          <td>${escapeHtml(tvShow.title ?? '')}</td>
          <td>${tvShow.year ?? ''}</td>
          <td>${tvShow.seasons ?? ''}</td>
          <td>${tvShow.episodes ?? ''}</td>
          <td>${tvShow.rating !== null && tvShow.rating !== undefined ? parseFloat(tvShow.rating).toFixed(1) + '/10' : ''}</td>
          <td><span class="watched-icon ${tvShow.watched ? 'watched' : 'unwatched'}">${tvShow.watched ? '✓' : '✗'}</span></td>
          <td class="review-cell">${getReviewCellContent(tvShow.review, tvShow.title, tvShow.year ? String(tvShow.year) : '')}</td>
          <td><a href="https://www.imdb.com/find?q=${encodeURIComponent(tvShow.title)}" target="_blank">Search</a></td>
          <td><span class="watched-icon ${tvShow.review_public ? 'watched' : 'unwatched'}">${tvShow.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-tv-btn" data-tv-id="${tvShow.id}" data-tv-title="${escapeHtml(tvShow.title)}" data-tv-year="${tvShow.year ?? ''}" data-tv-seasons="${tvShow.seasons ?? ''}" data-tv-episodes="${tvShow.episodes ?? ''}" data-tv-rating="${tvShow.rating ?? ''}" data-tv-watched="${tvShow.watched}" data-tv-review="${escapeHtml(tvShow.review || '')}" data-tv-review-public="${tvShow.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="tv-shows" data-next-up-item-id="${tvShow.id}">Next up</button>
            <button type="button" class="action-btn" data-progress-category="tv-shows" data-progress-item-id="${tvShow.id}" data-progress-title="${escapeHtml(tvShow.title)}">Update progress</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="tv-shows" data-collection-item-id="${tvShow.id}" data-collection-item-title="${escapeHtml(tvShow.title)}">Collect</button>
            ${tvShow.watched ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="tv-shows" data-completion-item-id="${tvShow.id}">Reflect</button>` : ''}
            <button class="action-btn delete-tv-btn" data-tv-id="${tvShow.id}">Delete</button>
          </td>
        `;
        window.OmniEpisodes?.appendRow(tr.cells[1], { ...tvShow, category: 'tv-shows' });
        tbody.appendChild(tr);

        // Display cached poster or fetch new one
        if (tvShow.poster_url) {
          displayTVPoster(tvShow.id, tvShow.poster_url, tvShow.title);
        } else if (shouldLookUpCover('tv-shows', tvShow.id, tvShow.title, tvShow.year)) {
          // API keys are now proxied through backend
          fetchTVPoster(tvShow.id, tvShow.title, tvShow.year);
        }
      });
    }
  } finally {
    isLoadingTVShows = false;
  }
}

// Anime functions
let isLoadingAnime = false;

async function loadAnime() {
  // Prevent duplicate simultaneous loads
  if (isLoadingAnime) {
    return;
  }

  isLoadingAnime = true;

  try {
    const search = document.getElementById('animeSearch').value;
    const sortVal = document.getElementById('animeSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/anime/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const anime = await res.json();
      const tbody = document.querySelector('#animeTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('animeCount');
      if (countElem) countElem.textContent = `${res.total} Anime`;
      anime.forEach((animeItem) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td id="anime-poster-${animeItem.id}"></td>
          <td>${escapeHtml(animeItem.title ?? '')}</td>
          <td class="table-cell-center">${animeItem.year ?? ''}</td>
          <td class="table-cell-center">${animeItem.seasons ?? ''}</td>
          <td class="table-cell-center">${animeItem.episodes ?? ''}</td>
          <td class="table-cell-center">${animeItem.rating !== null && animeItem.rating !== undefined ? parseFloat(animeItem.rating).toFixed(1) + '/10' : ''}</td>
          <td class="table-cell-center"><span class="watched-icon ${animeItem.watched ? 'watched' : 'unwatched'}">${animeItem.watched ? '✓' : '✗'}</span></td>
          <td class="review-cell">${getReviewCellContent(animeItem.review, animeItem.title, animeItem.year ? String(animeItem.year) : '')}</td>
          <td><a href="https://www.imdb.com/find?q=${encodeURIComponent(animeItem.title)}" target="_blank">Search</a></td>
          <td><span class="watched-icon ${animeItem.review_public ? 'watched' : 'unwatched'}">${animeItem.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-anime-btn" data-anime-id="${animeItem.id}" data-anime-title="${escapeHtml(animeItem.title)}" data-anime-year="${animeItem.year ?? ''}" data-anime-seasons="${animeItem.seasons ?? ''}" data-anime-episodes="${animeItem.episodes ?? ''}" data-anime-rating="${animeItem.rating ?? ''}" data-anime-watched="${animeItem.watched}" data-anime-review="${escapeHtml(animeItem.review || '')}" data-anime-review-public="${animeItem.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="anime" data-next-up-item-id="${animeItem.id}">Next up</button>
            <button type="button" class="action-btn" data-progress-category="anime" data-progress-item-id="${animeItem.id}" data-progress-title="${escapeHtml(animeItem.title)}">Update progress</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="anime" data-collection-item-id="${animeItem.id}" data-collection-item-title="${escapeHtml(animeItem.title)}">Collect</button>
            ${animeItem.watched ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="anime" data-completion-item-id="${animeItem.id}">Reflect</button>` : ''}
            <button class="action-btn delete-anime-btn" data-anime-id="${animeItem.id}">Delete</button>
          </td>
        `;
        window.OmniEpisodes?.appendRow(tr.cells[1], { ...animeItem, category: 'anime' });
        tbody.appendChild(tr);

        // Display cached poster or fetch new one
        if (animeItem.poster_url) {
          displayAnimePoster(animeItem.id, animeItem.poster_url, animeItem.title);
        } else if (shouldLookUpCover('anime', animeItem.id, animeItem.title, animeItem.year)) {
          // API keys are now proxied through backend
          fetchAnimePoster(animeItem.id, animeItem.title, animeItem.year);
        }
      });
    }
  } finally {
    isLoadingAnime = false;
  }
}

function displayAnimePoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`anime-poster-${id}`);
  if (cell && posterUrl) {
    let altText = 'Anime poster';
    if (title) {
      altText = `${title} anime poster`;
    } else {
      const row = cell.closest('tr');
      if (row && row.cells[1]) {
        altText = `${row.cells[1].textContent} anime poster`;
      }
    }
    // Construct image via DOM methods to avoid XSS
    cell.innerHTML = '';
    const img = document.createElement('img');
    setLibraryCover(img, posterUrl);
    img.alt = altText;
    img.style.width = '60px';
    img.style.maxHeight = '90px';
    img.style.objectFit = 'cover';
    img.style.borderRadius = '4px';
    img.loading = 'lazy';
    img.onclick = () => showImagePopup(posterUrl, altText);
    cell.appendChild(img);
  }
}

function displayTVPoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`tv-poster-${id}`);
  if (cell && posterUrl) {
    let altText = 'TV show poster';
    if (title) {
      altText = `${title} TV show poster`;
    } else {
      const row = cell.closest('tr');
      if (row && row.cells[1]) {
        altText = `${row.cells[1].textContent} TV show poster`;
      }
    }
    // Construct image via DOM methods to avoid XSS
    cell.innerHTML = '';
    const img = document.createElement('img');
    setLibraryCover(img, posterUrl);
    img.alt = altText;
    img.style.width = '60px';
    img.style.maxHeight = '90px';
    img.style.objectFit = 'cover';
    img.style.borderRadius = '4px';
    img.loading = 'lazy';
    img.onclick = () => showImagePopup(posterUrl, altText);
    cell.appendChild(img);
  }
}

async function fetchTVPoster(id, title, year) {
  // Create unique key for deduplication
  const cacheKey = `tv-${title}-${year}`;

  // Check if already fetching this poster
  if (posterFetchInProgress.has(cacheKey)) {
    // Wait for existing fetch to complete
    const existingPromise = posterFetchQueue.get(cacheKey);
    if (existingPromise) {
      try {
        const result = await existingPromise;
        if (result && result.posterUrl) {
          displayTVPoster(id, result.posterUrl, title);
        }
      } catch (err) {
        // Ignore errors from other fetch
      }
    }
    return;
  }

  await waitForPosterSlot();
  posterFetchInProgress.add(cacheKey);

  try {
    const proxyUrl = `${API_BASE}/api/proxy/omdb?title=${encodeURIComponent(title)}&year=${encodeURIComponent(year)}`;
    
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 30000);
    
    let res;
    try {
      res = await cachedProxyFetch(proxyUrl, {
        signal: controller.signal,
        headers: {
          'Accept': 'application/json'
        }
      });
      clearTimeout(timeoutId);
    } catch (fetchError) {
      clearTimeout(timeoutId);
      if (fetchError.name === 'AbortError') {
        console.warn(`OMDB API request timeout for "${title}". This may be due to network issues or VPN blocking.`);
      } else {
        console.warn(`Network error fetching poster for "${title}":`, fetchError.message);
      }
      return;
    }

    if (!res.ok) {
      if (res.status === 429) {
        console.warn('OMDB API rate limit reached. Posters will be fetched later.');
        return;
      }
      if (res.status === 503) {
        console.warn('OMDB API not configured on server.');
        return;
      }
      if (res.status === 504) {
        console.warn(`OMDB API timeout for "${title}". This may be due to network issues or VPN blocking.`);
        return;
      }
      if (res.status >= 500) {
        console.warn(`OMDB API server error (${res.status}) for "${title}". This may be due to network issues.`);
        return;
      }
      return;
    }

    let data;
    try {
      data = await res.json();
    } catch (jsonError) {
      console.warn(`Failed to parse OMDB API response for "${title}":`, jsonError);
      return;
    }

    if (data.Error) {
      console.warn(`OMDB API error for "${title}": ${data.Error}`);
      return;
    }

    if (data && data.Poster && data.Poster !== 'N/A') {
      // OMDb looked up the member's own title (and year), so its poster is theirs; OMDb's
      // spelling of the title is never saved over what the member typed.
      await saveTVPosterUrl(id, data.Poster);
      displayTVPoster(id, data.Poster, title);

      const result = { posterUrl: data.Poster };
      posterFetchQueue.set(cacheKey, Promise.resolve(result));
      return result;
    }
  } catch (err) {
    console.error('Error fetching TV show poster:', err);
    posterFetchQueue.set(cacheKey, Promise.resolve(null));
  } finally {
    releasePosterSlot();
    setTimeout(() => {
      posterFetchInProgress.delete(cacheKey);
      posterFetchQueue.delete(cacheKey);
    }, 1000);
  }
}

async function saveTVPosterUrl(id, posterUrl) {
  try {
    const updateData = { poster_url: posterUrl };
    await authenticatedFetch(`${API_BASE}/tv-shows/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updateData),
    });
  } catch (err) {
    console.error('Error saving TV show poster URL:', err);
  }
}

async function fetchAnimePoster(id, title, year) {
  const cacheKey = `anime-${title}-${year}`;

  if (posterFetchInProgress.has(cacheKey)) {
    const existingPromise = posterFetchQueue.get(cacheKey);
    if (existingPromise) {
      try {
        const result = await existingPromise;
        if (result && result.posterUrl) {
          displayAnimePoster(id, result.posterUrl, title);
        }
      } catch (err) {
        // Ignore errors from other fetch
      }
    }
    return;
  }

  await waitForPosterSlot();
  posterFetchInProgress.add(cacheKey);

  try {
    // A few hits, so the match below can pass over a sequel or a different show.
    const proxyUrl = `${API_BASE}/api/proxy/jikan?query=${encodeURIComponent(title)}&limit=5`;
    
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 30000);
    
    let res;
    try {
      res = await cachedProxyFetch(proxyUrl, {
        signal: controller.signal,
        headers: {
          'Accept': 'application/json'
        }
      });
      clearTimeout(timeoutId);
    } catch (fetchError) {
      clearTimeout(timeoutId);
      if (fetchError.name === 'AbortError') {
        console.warn(`Jikan API request timeout for "${title}". This may be due to network issues or VPN blocking.`);
      } else {
        console.warn(`Network error fetching poster for "${title}":`, fetchError.message);
      }
      return;
    }

    if (!res.ok) {
      if (res.status === 429) {
        console.warn('Jikan API rate limit reached. Posters will be fetched later.');
        return;
      }
      if (res.status === 504) {
        console.warn(`Jikan API timeout for "${title}". This may be due to network issues or VPN blocking.`);
        return;
      }
      if (res.status >= 500) {
        console.warn(`Jikan API server error (${res.status}) for "${title}". This may be due to network issues.`);
        return;
      }
      return;
    }

    let data;
    try {
      data = await res.json();
    } catch (jsonError) {
      console.warn(`Failed to parse Jikan API response for "${title}":`, jsonError);
      return;
    }

    // Jikan is a free-text search, so its first hit can be another show entirely.
    const withArt = (data && Array.isArray(data.data) ? data.data : [])
      .filter(entry => entry && (entry.images?.jpg?.large_image_url || entry.images?.jpg?.image_url));
    const anime = pickTitleMatch(withArt, title, entry => [
      entry.title, entry.title_english, entry.title_japanese,
      ...(Array.isArray(entry.title_synonyms) ? entry.title_synonyms : []),
      ...(Array.isArray(entry.titles) ? entry.titles.map(t => t && t.title) : []),
    ], entry => entry.year || entry.aired?.prop?.from?.year || null, year);
    if (anime) {
      const posterUrl = anime.images.jpg.large_image_url || anime.images.jpg.image_url;
      await saveAnimePosterUrl(id, posterUrl);
      displayAnimePoster(id, posterUrl, title);

      const result = { posterUrl: posterUrl };
      posterFetchQueue.set(cacheKey, Promise.resolve(result));
      return result;
    }
  } catch (err) {
    console.error('Error fetching anime poster:', err);
    posterFetchQueue.set(cacheKey, Promise.resolve(null));
  } finally {
    releasePosterSlot();
    setTimeout(() => {
      posterFetchInProgress.delete(cacheKey);
      posterFetchQueue.delete(cacheKey);
    }, 1000);
  }
}

async function saveAnimePosterUrl(id, posterUrl) {
  try {
    const updateData = { poster_url: posterUrl };
    await authenticatedFetch(`${API_BASE}/anime/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updateData),
    });
  } catch (err) {
    console.error('Error saving anime poster URL:', err);
  }
}

// Video Game functions
let isLoadingVideoGames = false;

async function loadVideoGames() {
  // Prevent duplicate simultaneous loads
  if (isLoadingVideoGames) {
    return;
  }

  isLoadingVideoGames = true;

  try {
    const search = document.getElementById('videoGameSearch').value;
    const sortVal = document.getElementById('videoGameSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/video-games/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const videoGames = await res.json();
      const tbody = document.querySelector('#videoGameTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('videoGameCount');
      if (countElem) countElem.textContent = `${res.total} Video Game${res.total === 1 ? '' : 's'}`;
      videoGames.forEach((game) => {
        const tr = document.createElement('tr');
        const releaseDateStr = game.release_date ? new Date(game.release_date).toLocaleDateString() : '';
        tr.innerHTML = `
          <td id="video-game-poster-${game.id}"></td>
          <td>${escapeHtml(game.title)}</td>
          <td>${releaseDateStr}</td>
          <td>${game.genres ? escapeHtml(game.genres) : ''}</td>
          <td><span class="watched-icon ${game.played ? 'watched' : 'unwatched'}">${game.played ? '✓' : '✗'}</span></td>
          <td>${game.rating !== null && game.rating !== undefined ? parseFloat(game.rating).toFixed(1) + '/10' : ''}</td>
          <td>${safeHttpUrl(game.rawg_link) ? `<a href="${escapeHtml(safeHttpUrl(game.rawg_link))}" target="_blank" rel="noopener noreferrer">View on RAWG</a>` : ''}</td>
          <td class="review-cell">${getReviewCellContent(game.review, game.title, game.release_date ? new Date(game.release_date).toLocaleDateString() : (game.genres || ''))}</td>
          <td><span class="watched-icon ${game.review_public ? 'watched' : 'unwatched'}">${game.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-video-game-btn" data-game-id="${game.id}" data-game-title="${escapeHtml(game.title)}" data-game-release-date="${game.release_date ? game.release_date.split('T')[0] : ''}" data-game-genres="${escapeHtml(game.genres || '')}" data-game-rating="${game.rating ?? ''}" data-game-played="${game.played}" data-game-review="${escapeHtml(game.review || '')}" data-game-review-public="${game.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="video-games" data-next-up-item-id="${game.id}">Next up</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="video-games" data-collection-item-id="${game.id}" data-collection-item-title="${escapeHtml(game.title)}">Collect</button>
            ${game.played ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="video-games" data-completion-item-id="${game.id}">Reflect</button>` : ''}
            <button class="action-btn delete-video-game-btn" data-game-id="${game.id}">Delete</button>
          </td>
        `;
        tbody.appendChild(tr);

        if (game.cover_art_url) {
          displayVideoGamePoster(game.id, game.cover_art_url, game.title);
        } else if (shouldLookUpCover('video-games', game.id, game.title)) {
          // API keys are now proxied through backend
          fetchVideoGameMetadata(game.id, game.title, { genres: game.genres, release_date: game.release_date, rawg_link: game.rawg_link });
        }
      });
    }
  } finally {
    isLoadingVideoGames = false;
  }
}

function displayVideoGamePoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`video-game-poster-${id}`);
  if (cell && posterUrl) {
    let altText = 'Video game cover art';
    if (title) {
      altText = `${title} video game cover art`;
    } else {
      const row = cell.closest('tr');
      if (row && row.cells[1]) {
        altText = `${row.cells[1].textContent} video game cover art`;
      }
    }
    const img = document.createElement('img');
    setLibraryCover(img, posterUrl);
    img.alt = altText;
    img.style.width = '60px';
    img.style.maxHeight = '90px';
    img.style.objectFit = 'cover';
    img.style.borderRadius = '4px';
    img.loading = 'lazy';
    img.onclick = () => showImagePopup(posterUrl, altText);
    cell.innerHTML = '';
    cell.appendChild(img);
  }
}

// Lookups save metadata after the list renders, so the Edit button's data-* values go stale.
// Keep them in step, or a later edit would send the old blanks and erase what the lookup saved.
function syncEditButtonData(row, selector, values) {
  const btn = row.querySelector(selector);
  if (!btn) return;
  Object.entries(values).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== '') btn.dataset[key] = String(value);
  });
}

function updateVideoGameRowMetadata(id, genres, rawgLink, releaseDate) {
  const row = document.querySelector(`#video-game-poster-${id}`)?.closest('tr');
  if (!row || row === editingRowElement) return;
  syncEditButtonData(row, '.edit-video-game-btn', {
    gameGenres: genres,
    gameReleaseDate: releaseDate ? String(releaseDate).split('T')[0] : '',
  });

  if (releaseDate && row.cells[2]) {
    const date = new Date(releaseDate);
    row.cells[2].textContent = date.toLocaleDateString();
  }

  if (genres && row.cells[3]) {
    row.cells[3].textContent = genres;
  }

  if (row.cells[6] && safeHttpUrl(rawgLink)) {
    row.cells[6].innerHTML = `<a href="${escapeHtml(safeHttpUrl(rawgLink))}" target="_blank" rel="noopener noreferrer">View on RAWG</a>`;
  }
}

async function fetchVideoGameMetadata(id, title, existing = {}) {
  // Create unique key for deduplication
  const cacheKey = `video-game-${title}`;

  // Check if already fetching this metadata
  if (posterFetchInProgress.has(cacheKey)) {
    // Wait for existing fetch to complete
    const existingPromise = posterFetchQueue.get(cacheKey);
    if (existingPromise) {
      try {
        const result = await existingPromise;
        if (result && result.cover_art_url) {
          await applyVideoGameMetadata(id, title, existing, result);
        }
      } catch (err) {
        // Ignore errors from other fetch
      }
    }
    return;
  }

  // Create the fetch promise first and add it to the queue BEFORE marking as in progress
  // This prevents race conditions where concurrent requests might not find the promise
  // Double-check pattern: verify it's still not in progress after creating promise
  const fetchPromise = (async () => {
    try {
      const proxyUrl = `${API_BASE}/api/proxy/rawg?search=${encodeURIComponent(title)}`;
      
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 30000);
      
      let res;
      try {
        res = await cachedProxyFetch(proxyUrl, {
          signal: controller.signal,
          headers: {
            'Accept': 'application/json'
          }
        });
        clearTimeout(timeoutId);
      } catch (fetchError) {
        clearTimeout(timeoutId);
        if (fetchError.name === 'AbortError') {
          console.warn(`RAWG API request timeout for "${title}". This may be due to network issues or VPN blocking.`);
        } else {
          console.warn(`Network error fetching metadata for "${title}":`, fetchError.message);
        }
        return null;
      }

      if (!res.ok) {
        if (res.status === 429) {
          console.warn('RAWG API rate limit reached. Metadata will be fetched later.');
          return null;
        }
        if (res.status === 503) {
          console.warn('RAWG API not configured on server.');
          return null;
        }
        if (res.status === 504) {
          console.warn(`RAWG API timeout for "${title}". This may be due to network issues or VPN blocking.`);
          return null;
        }
        if (res.status >= 500) {
          console.warn(`RAWG API server error (${res.status}) for "${title}". This may be due to network issues.`);
          return null;
        }
        return null;
      }

      let data;
      try {
        data = await res.json();
      } catch (jsonError) {
        console.warn(`Failed to parse RAWG API response for "${title}":`, jsonError);
        return null;
      }

      if (data.error) {
        console.warn(`RAWG API error for "${title}": ${data.error}`);
        return null;
      }
      // RAWG is a free-text search too: only a game named like the member's counts.
      const withArt = (data && Array.isArray(data.results) ? data.results : []).filter(entry => entry && entry.background_image);
      const game = pickTitleMatch(withArt, title, entry => [entry.name]);
      if (game) {
        const result = {
          cover_art_url: game.background_image,
          genres: Array.isArray(game.genres) ? game.genres.map(g => g.name).join(', ') || null : null,
          rawg_link: game.slug ? `https://rawg.io/games/${game.slug}` : null,
          release_date: game.released || null,
        };
        await applyVideoGameMetadata(id, title, existing, result);
        return result;
      }
      return null;
    } catch (err) {
      console.error('Error fetching video game metadata:', err);
      return null;
    }
  })();

  // Add promise to queue BEFORE marking as in progress to prevent race conditions
  // Double-check: if another request added it while we were creating the promise, use that one
  const existingPromise = posterFetchQueue.get(cacheKey);
  if (existingPromise) {
    // Another request beat us to it, use their promise
    try {
      const result = await existingPromise;
      if (result && result.cover_art_url) {
        await applyVideoGameMetadata(id, title, existing, result);
      }
    } catch (err) {
      // Ignore errors from other fetch
    }
    return;
  }
  
  await waitForPosterSlot();
  posterFetchQueue.set(cacheKey, fetchPromise);
  posterFetchInProgress.add(cacheKey);

  try {
    const result = await fetchPromise;
    return result;
  } finally {
    releasePosterSlot();
    setTimeout(() => {
      posterFetchInProgress.delete(cacheKey);
      posterFetchQueue.delete(cacheKey);
    }, 1000);
  }
}

// Save and show a matched game's cover. Genres, release date and RAWG link only fill
// blanks, and the member's title is never touched.
async function applyVideoGameMetadata(id, title, existing, result) {
  const genres = existing?.genres ? null : result.genres;
  const rawgLink = existing?.rawg_link ? null : result.rawg_link;
  const releaseDate = existing?.release_date ? null : result.release_date;
  await saveVideoGameMetadata(id, result.cover_art_url, genres, rawgLink, releaseDate);
  displayVideoGamePoster(id, result.cover_art_url, title);
  updateVideoGameRowMetadata(id, genres, rawgLink, releaseDate);
}

async function saveVideoGameMetadata(id, coverArtUrl, genres, rawgLink, releaseDate) {
  try {
    const updateData = { cover_art_url: coverArtUrl };
    if (genres) updateData.genres = genres;
    if (rawgLink) updateData.rawg_link = rawgLink;
    if (releaseDate) updateData.release_date = releaseDate;
    await authenticatedFetch(`${API_BASE}/video-games/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updateData),
    });
  } catch (err) {
    console.error('Error saving video game metadata:', err);
  }
}

async function deleteVideoGame(id) {
  if (!confirm('Are you sure you want to delete this video game?')) return;
  const res = await authenticatedFetch(`${API_BASE}/video-games/${id}`, { method: 'DELETE' });
  if (res.ok) loadVideoGames();
}

window.enableVideoGameEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.gameId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  const title = btn.dataset.gameTitle || '';
  const releaseDate = btn.dataset.gameReleaseDate || '';
  const genres = btn.dataset.gameGenres || '';
  const ratingVal = btn.dataset.gameRating || '';
  const played = btn.dataset.gamePlayed === 'true';
  const review = btn.dataset.gameReview || '';
  const reviewPublic = btn.dataset.gameReviewPublic === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-video-game-title" value="${escapeHtml(title)}">`;
  row.cells[2].innerHTML = `<input type="date" id="edit-video-game-release-date" value="${releaseDate}">`;
  row.cells[3].innerHTML = `<input type="text" id="edit-video-game-genres" value="${escapeHtml(genres)}">`;
  row.cells[4].innerHTML = `<input type="checkbox" id="edit-video-game-played" ${played ? 'checked' : ''}>`;
  row.cells[5].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-video-game-rating" value="${ratingVal}">`;
  row.cells[7].innerHTML = `<textarea id="edit-video-game-review" class="review-textarea" data-review-quality-input>${escapeHtml(review)}</textarea>${reviewQualityHintHtml('edit-video-game-review')}`;
  const videoGameReviewTextarea = document.getElementById('edit-video-game-review');
  if (videoGameReviewTextarea) {
    videoGameReviewTextarea.style.height = 'auto';
    videoGameReviewTextarea.style.height = Math.max(60, videoGameReviewTextarea.scrollHeight) + 'px';
    videoGameReviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(videoGameReviewTextarea);
  }
  row.cells[8].innerHTML = `<input type="checkbox" id="edit-video-game-review-public" ${reviewPublic ? 'checked' : ''}>`;
  row.cells[9].innerHTML = `
    <button class="action-btn save-video-game-btn" data-game-id="${id}" data-was-complete="${played}" data-completion-category="video-games">Save</button>
    <button class="action-btn cancel-video-game-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'videoGameTable');
};

window.saveVideoGameEdit = async function (btn) {
  const id = parseInt(btn.dataset.gameId, 10);
  const title = document.getElementById('edit-video-game-title').value;
  const releaseDate = document.getElementById('edit-video-game-release-date').value;
  const genres = document.getElementById('edit-video-game-genres').value;
  const played = document.getElementById('edit-video-game-played').checked;
  const ratingVal = document.getElementById('edit-video-game-rating').value;
  const reviewVal = document.getElementById('edit-video-game-review') ? document.getElementById('edit-video-game-review').value : '';

  const updateData = { title };
  updateData.release_date = releaseDate || null;
  updateData.genres = genres || null;
  updateData.played = played;
  updateData.rating = ratingVal === '' ? null : parseFloat(ratingVal);
  if (reviewVal !== undefined) updateData.review = reviewVal;
  const reviewPublicEl = document.getElementById('edit-video-game-review-public');
  if (reviewPublicEl) updateData.review_public = reviewPublicEl.checked;

  const res = await authenticatedFetch(`${API_BASE}/video-games/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updateData),
  });

  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && played) openCompletionMoment('video-games', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('videoGameTable');
    loadVideoGames();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelVideoGameEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('videoGameTable');
  loadVideoGames();
};

let isLoadingMusic = false;

async function loadMusic() {
  if (isLoadingMusic) {
    return;
  }

  isLoadingMusic = true;

  try {
    const search = document.getElementById('musicSearch').value;
    const sortVal = document.getElementById('musicSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/music/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const music = await res.json();
      const tbody = document.querySelector('#musicTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('musicCount');
      if (countElem) countElem.textContent = `${res.total} Music`;
      music.forEach((item) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td id="music-poster-${item.id}"></td>
          <td>${escapeHtml(item.title)}</td>
          <td>${escapeHtml(item.artist ?? '')}</td>
          <td>${item.year ?? ''}</td>
          <td>${item.genre ? escapeHtml(item.genre) : ''}</td>
          <td>${item.rating !== null && item.rating !== undefined ? parseFloat(item.rating).toFixed(1) + '/10' : ''}</td>
          <td><span class="watched-icon ${item.listened ? 'watched' : 'unwatched'}">${item.listened ? '✓' : '✗'}</span></td>
          <td class="review-cell">${getReviewCellContent(item.review, item.title, item.artist || '')}</td>
          <td><span class="watched-icon ${item.review_public ? 'watched' : 'unwatched'}">${item.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-music-btn" data-music-id="${item.id}" data-music-title="${escapeHtml(item.title)}" data-music-artist="${escapeHtml(item.artist ?? '')}" data-music-year="${item.year ?? ''}" data-music-genre="${escapeHtml(item.genre || '')}" data-music-rating="${item.rating ?? ''}" data-music-listened="${item.listened}" data-music-review="${escapeHtml(item.review || '')}" data-music-review-public="${item.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="music" data-next-up-item-id="${item.id}">Next up</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="music" data-collection-item-id="${item.id}" data-collection-item-title="${escapeHtml(item.title)}">Collect</button>
            ${item.listened ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="music" data-completion-item-id="${item.id}">Reflect</button>` : ''}
            <button class="action-btn delete-music-btn" data-music-id="${item.id}">Delete</button>
          </td>
        `;
        tbody.appendChild(tr);

        if (item.cover_art_url) {
          displayMusicPoster(item.id, item.cover_art_url, item.title);
        } else if (shouldLookUpCover('music', item.id, item.title, item.artist)) {
          fetchMusicMetadata(item.id, item.title, item.artist, { year: item.year, genre: item.genre });
        }
      });
    }
  } finally {
    isLoadingMusic = false;
  }
}

function displayMusicPoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`music-poster-${id}`);
  if (cell && posterUrl) {
    let altText = 'Music cover art';
    if (title) {
      altText = `${title} music cover art`;
    } else {
      const row = cell.closest('tr');
      if (row && row.cells[1]) {
        altText = `${row.cells[1].textContent} music cover art`;
      }
    }
    const img = document.createElement('img');
    setLibraryCover(img, posterUrl);
    img.alt = altText;
    img.style.width = '60px';
    img.style.maxHeight = '90px';
    img.style.objectFit = 'cover';
    img.style.borderRadius = '4px';
    img.loading = 'lazy';
    img.onclick = () => showImagePopup(posterUrl, altText);
    cell.innerHTML = '';
    cell.appendChild(img);
  }
}

/* Cover lookups run unattended for every row without art, and a search's first
   hit is often a different record ("Blonde" came back as "Moon River - Single").
   So a lookup only takes a hit whose title and artist/author agree with what the
   member saved, and it only ever fills the cover plus a blank year or genre: the
   member's own title and artist/author are never rewritten. */
function normalizeCoverMatchText(value) {
  const raw = String(value ?? '').trim();
  const text = raw
    .normalize('NFKD').replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
    .replace(/^(the|a|an) (?=\S)/, '');
  // Titles made only of symbols (Ed Sheeran's "÷") still compare as typed.
  return text || raw.toLowerCase();
}

function coverMatchTitle(value) {
  let text = String(value ?? '').trim().replace(/\s+-\s+(single|ep)$/i, '');
  // "(Deluxe Edition)", "[Remastered]" and other trailing tags name the same record.
  let previous;
  do {
    previous = text;
    text = text.replace(/\s*[([][^()[\]]*[)\]]$/, '').trim();
  } while (text && text !== previous);
  return normalizeCoverMatchText(text);
}

function coverCreatorsMatch(wanted, creators) {
  const want = normalizeCoverMatchText(wanted);
  if (!want) return false;
  const wantTokens = want.split(' ');
  return (creators || []).some((creator) => {
    const have = normalizeCoverMatchText(creator);
    if (!have) return false;
    if (have.replace(/ /g, '') === want.replace(/ /g, '')) return true;
    const haveTokens = have.split(' ');
    // "Beyonce" matches "Beyonce & JAY-Z"; "Tolkien" matches "J.R.R. Tolkien".
    const within = (small, big) => small.some(token => token.length >= 3) && small.every(token => big.includes(token));
    return within(wantTokens, haveTokens) || within(haveTokens, wantTokens);
  });
}

function coverTitlesMatch(wanted, candidate, allowSubtitle) {
  const want = coverMatchTitle(wanted);
  if (!want) return false;
  if (coverMatchTitle(candidate) === want) return true;
  if (!allowSubtitle) return false;
  // "Sapiens" vs "Sapiens: A Brief History of Humankind", only once the creator agrees.
  const main = text => coverMatchTitle(String(text ?? '').split(/:\s|\s[-–—]\s/)[0]);
  return main(candidate) === want || coverMatchTitle(candidate) === main(wanted);
}

// For kinds with no creator to check (anime, games): the first result one of whose
// names is the member's title. Exact names win over subtitle matches ("Frieren" and
// "Frieren: Beyond Journey's End"), and a hit from the member's year wins a tie.
function pickTitleMatch(results, title, names, yearOf = null, year = null) {
  const list = (results || []).filter(Boolean);
  const byYear = hits => (year && yearOf ? hits.find(hit => Number(yearOf(hit)) === Number(year)) : null) || hits[0] || null;
  const matching = subtitle => list.filter(entry => (names(entry) || []).some(name => name && coverTitlesMatch(title, name, subtitle)));
  return byYear(matching(false)) || byYear(matching(true));
}

// The first search result that is confidently the member's record, or null.
function pickConfidentCoverMatch(results, title, creator, describe) {
  const hasCreator = Boolean(String(creator ?? '').trim());
  const candidates = (results || []).filter(Boolean).map((entry) => ({entry, ...describe(entry)}));
  // A full album or book beats a single or EP of the same name.
  const isShort = candidate => /\s-\s(single|ep)\s*$/i.test(String(candidate.title ?? ''));
  const ordered = candidates.filter(c => !isShort(c)).concat(candidates.filter(isShort));
  const match = ordered.find((candidate) => {
    if (hasCreator && !coverCreatorsMatch(creator, candidate.creators)) return false;
    return coverTitlesMatch(title, candidate.title, hasCreator);
  });
  return match ? match.entry : null;
}

async function fetchMusicMetadata(id, title, artist, existing = {}) {
  const cacheKey = `music-${title}-${artist}`;
  const row = document.querySelector(`#music-poster-${id}`)?.closest('tr');
  const current = () => row && row !== editingRowElement
    && document.querySelector(`#music-poster-${id}`)?.closest('tr') === row;
  let pending = posterFetchQueue.get(cacheKey);
  if (!pending) {
    posterFetchInProgress.add(cacheKey);
    pending = (async () => {
      await waitForPosterSlot();
      try {
        try {
          const searchQuery = artist ? `${title} ${artist}` : title;
          const proxyUrl = `${API_BASE}/api/proxy/itunes?query=${encodeURIComponent(searchQuery)}&entity=album`;

          const controller = new AbortController();
          const timeoutId = setTimeout(() => controller.abort(), 30000);

          let res;
          try {
            res = await cachedProxyFetch(proxyUrl, {
              signal: controller.signal,
              headers: {
                'Accept': 'application/json'
              }
            });
            clearTimeout(timeoutId);
          } catch (fetchError) {
            clearTimeout(timeoutId);
            if (fetchError.name === 'AbortError') {
              console.warn(`iTunes API request timeout for "${title}". This may be due to network issues or VPN blocking.`);
            } else {
              console.warn(`Network error fetching metadata for "${title}":`, fetchError.message);
            }
            return null;
          }

          if (!res.ok) {
            if (res.status === 429) {
              console.warn('iTunes API rate limit reached. Metadata will be fetched later.');
              return null;
            }
            if (res.status === 503) {
              console.warn('iTunes API not available.');
              return null;
            }
            if (res.status === 504) {
              console.warn(`iTunes API timeout for "${title}". This may be due to network issues or VPN blocking.`);
              return null;
            }
            if (res.status >= 500) {
              console.warn(`iTunes API server error (${res.status}) for "${title}". This may be due to network issues.`);
              return null;
            }
            return null;
          }

          let data;
          try {
            data = await res.json();
          } catch (jsonError) {
            console.warn(`Failed to parse iTunes API response for "${title}":`, jsonError);
            return null;
          }

          if (data.errorMessage) {
            console.warn(`iTunes API error for "${title}": ${data.errorMessage}`);
            return null;
          }
          const album = pickConfidentCoverMatch(data && data.results, title, artist, entry => ({
            title: entry.collectionName || entry.trackName,
            creators: [entry.artistName],
          }));
          const coverArtUrl = album ? (album.artworkUrl100 || album.artworkUrl60 || null) : null;
          if (coverArtUrl) {
            const albumYear = album.releaseDate ? parseInt(album.releaseDate.split('-')[0], 10) || null : null;
            const albumGenre = album.primaryGenreName || null;
            return { cover_art_url: coverArtUrl, year: albumYear, genre: albumGenre };
          }
          return null;
        } catch (err) {
          console.error('Error fetching music metadata:', err);
          return null;
        }

      } finally { releasePosterSlot(); }
    })();
    posterFetchQueue.set(cacheKey, pending);
    pending.finally(() => setTimeout(() => {
      if (posterFetchQueue.get(cacheKey) === pending) {
        posterFetchQueue.delete(cacheKey); posterFetchInProgress.delete(cacheKey);
      }
    }, 1000)).catch(() => {});
  }
  try {
    const result = await pending;
    if (!result?.cover_art_url || !current()) return;
    // Year and genre only fill blanks; title and artist stay exactly as the member saved them.
    const year = existing?.year ? null : result.year;
    const genre = existing?.genre ? null : result.genre;
    await saveMusicMetadata(id, result.cover_art_url, year, genre);
    if (!current()) return;
    displayMusicPoster(id, result.cover_art_url, title);
    updateMusicRowMetadata(id, null, year, genre);
  } catch (error) { console.error('Error fetching music metadata:', error); }
}

function updateMusicRowMetadata(id, artist, year, genre) {
  const row = document.querySelector(`#music-poster-${id}`)?.closest('tr');
  if (!row || row === editingRowElement) return;
  syncEditButtonData(row, '.edit-music-btn', {
    musicArtist: artist,
    musicYear: year,
    musicGenre: genre,
  });

  if (artist && row.cells[2]) {
    row.cells[2].textContent = artist;
  }

  if (year && row.cells[3]) {
    row.cells[3].textContent = year;
  }

  if (genre && row.cells[4]) {
    row.cells[4].textContent = genre;
  }
}

async function saveMusicMetadata(id, coverArtUrl, year, genre) {
  try {
    const updateData = { cover_art_url: coverArtUrl };
    if (year) updateData.year = year;
    if (genre) updateData.genre = genre;
    await authenticatedFetch(`${API_BASE}/music/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updateData),
    });
  } catch (err) {
    console.error('Error saving music metadata:', err);
  }
}

async function deleteMusic(id) {
  if (!confirm('Are you sure you want to delete this music?')) return;
  const res = await authenticatedFetch(`${API_BASE}/music/${id}`, { method: 'DELETE' });
  if (res.ok) loadMusic();
}

window.enableMusicEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.musicId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  const title = btn.dataset.musicTitle || '';
  const artist = btn.dataset.musicArtist || '';
  const year = btn.dataset.musicYear || '';
  const genre = btn.dataset.musicGenre || '';
  const ratingVal = btn.dataset.musicRating || '';
  const listened = btn.dataset.musicListened === 'true';
  const review = btn.dataset.musicReview || '';
  const reviewPublic = btn.dataset.musicReviewPublic === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-music-title" value="${escapeHtml(title)}">`;
  row.cells[2].innerHTML = `<input type="text" id="edit-music-artist" value="${escapeHtml(artist)}">`;
  row.cells[3].innerHTML = `<input type="number" id="edit-music-year" value="${escapeHtml(year)}">`;
  row.cells[4].innerHTML = `<input type="text" id="edit-music-genre" value="${escapeHtml(genre)}">`;
  row.cells[5].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-music-rating" value="${ratingVal}">`;
  row.cells[6].innerHTML = `<input type="checkbox" id="edit-music-listened" ${listened ? 'checked' : ''}>`;
  row.cells[7].innerHTML = `<textarea id="edit-music-review" class="review-textarea" data-review-quality-input>${escapeHtml(review)}</textarea>${reviewQualityHintHtml('edit-music-review')}`;
  const musicReviewTextarea = document.getElementById('edit-music-review');
  if (musicReviewTextarea) {
    musicReviewTextarea.style.height = 'auto';
    musicReviewTextarea.style.height = Math.max(60, musicReviewTextarea.scrollHeight) + 'px';
    musicReviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(musicReviewTextarea);
  }
  row.cells[8].innerHTML = `<input type="checkbox" id="edit-music-review-public" ${reviewPublic ? 'checked' : ''}>`;
  row.cells[9].innerHTML = `
    <button class="action-btn save-music-btn" data-music-id="${id}" data-was-complete="${listened}" data-completion-category="music">Save</button>
    <button class="action-btn cancel-music-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'musicTable');
};

window.saveMusicEdit = async function (btn) {
  const id = parseInt(btn.dataset.musicId, 10);
  const title = document.getElementById('edit-music-title').value;
  const artist = document.getElementById('edit-music-artist').value;
  const year = parseInt(document.getElementById('edit-music-year').value, 10);
  const genre = document.getElementById('edit-music-genre').value;
  const listened = document.getElementById('edit-music-listened').checked;
  const ratingVal = document.getElementById('edit-music-rating').value;
  const reviewVal = document.getElementById('edit-music-review') ? document.getElementById('edit-music-review').value : '';

  const updateData = { title, artist, year };
  updateData.genre = genre || null;
  updateData.listened = listened;
  updateData.rating = ratingVal === '' ? null : parseFloat(ratingVal);
  if (reviewVal !== undefined) updateData.review = reviewVal;
  const reviewPublicEl = document.getElementById('edit-music-review-public');
  if (reviewPublicEl) updateData.review_public = reviewPublicEl.checked;

  const res = await authenticatedFetch(`${API_BASE}/music/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updateData),
  });

  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && listened) openCompletionMoment('music', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('musicTable');
    loadMusic();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelMusicEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('musicTable');
  loadMusic();
};

let isLoadingBooks = false;

async function loadBooks() {
  if (isLoadingBooks) {
    return;
  }

  isLoadingBooks = true;

  try {
    const search = document.getElementById('bookSearch').value;
    const sortVal = document.getElementById('bookSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/books/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const books = await res.json();
      const tbody = document.querySelector('#bookTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('bookCount');
      if (countElem) countElem.textContent = `${res.total} Book${res.total === 1 ? '' : 's'}`;
      books.forEach((book) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td id="book-poster-${book.id}"></td>
          <td>${escapeHtml(book.title)}</td>
          <td>${escapeHtml(book.author ?? '')}</td>
          <td>${book.year ?? ''}</td>
          <td>${book.genre ? escapeHtml(book.genre) : ''}</td>
          <td>${book.rating !== null && book.rating !== undefined ? parseFloat(book.rating).toFixed(1) + '/10' : ''}</td>
          <td><span class="watched-icon ${book.read ? 'watched' : 'unwatched'}">${book.read ? '✓' : '✗'}</span></td>
          <td class="review-cell">${getReviewCellContent(book.review, book.title, book.author || '')}</td>
          <td><span class="watched-icon ${book.review_public ? 'watched' : 'unwatched'}">${book.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-book-btn" data-book-id="${book.id}" data-book-title="${escapeHtml(book.title)}" data-book-author="${escapeHtml(book.author ?? '')}" data-book-year="${book.year ?? ''}" data-book-genre="${escapeHtml(book.genre || '')}" data-book-rating="${book.rating ?? ''}" data-book-read="${book.read}" data-book-review="${escapeHtml(book.review || '')}" data-book-review-public="${book.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="books" data-next-up-item-id="${book.id}">Next up</button>
            <button type="button" class="action-btn" data-progress-category="books" data-progress-item-id="${book.id}" data-progress-title="${escapeHtml(book.title)}">Update progress</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="books" data-collection-item-id="${book.id}" data-collection-item-title="${escapeHtml(book.title)}">Collect</button>
            ${book.read ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="books" data-completion-item-id="${book.id}">Reflect</button>` : ''}
            <button class="action-btn delete-book-btn" data-book-id="${book.id}">Delete</button>
          </td>
        `;
        appendLibraryProgress(tr.cells[1], { ...book, category: 'books' }, book.read);
        tbody.appendChild(tr);

        if (book.cover_art_url) {
          displayBookPoster(book.id, book.cover_art_url, book.title);
        } else if (shouldLookUpCover('books', book.id, book.title, book.author)) {
          fetchBookMetadata(book.id, book.title, book.author, { year: book.year, genre: book.genre });
        }
      });
    }
  } finally {
    isLoadingBooks = false;
  }
}

function displayBookPoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`book-poster-${id}`);
  if (cell && posterUrl) {
    let altText = 'Book cover art';
    if (title) {
      altText = `${title} book cover art`;
    } else {
      const row = cell.closest('tr');
      if (row && row.cells[1]) {
        altText = `${row.cells[1].textContent} book cover art`;
      }
    }
    const img = document.createElement('img');
    setLibraryCover(img, posterUrl);
    img.alt = altText;
    img.style.width = '60px';
    img.style.maxHeight = '90px';
    img.style.objectFit = 'cover';
    img.style.borderRadius = '4px';
    img.loading = 'lazy';
    img.onclick = () => showImagePopup(posterUrl, altText);
    cell.innerHTML = '';
    cell.appendChild(img);
  }
}

async function fetchBookMetadata(id, title, author, existing = {}) {
  const cacheKey = `book-${title}-${author}`;
  const row = document.querySelector(`#book-poster-${id}`)?.closest('tr');
  const current = () => row && row !== editingRowElement
    && document.querySelector(`#book-poster-${id}`)?.closest('tr') === row;
  let pending = posterFetchQueue.get(cacheKey);
  if (!pending) {
    posterFetchInProgress.add(cacheKey);
    pending = (async () => {
      await waitForPosterSlot();
      try {
        try {
          const searchQuery = author ? `${title} ${author}` : title;
          const proxyUrl = `${API_BASE}/api/proxy/openlibrary?query=${encodeURIComponent(searchQuery)}`;

          const controller = new AbortController();
          const timeoutId = setTimeout(() => controller.abort(), 30000);

          let res;
          try {
            res = await cachedProxyFetch(proxyUrl, {
              signal: controller.signal,
              headers: {
                'Accept': 'application/json'
              }
            });
            clearTimeout(timeoutId);
          } catch (fetchError) {
            clearTimeout(timeoutId);
            if (fetchError.name === 'AbortError') {
              console.warn(`Open Library API request timeout for "${title}". This may be due to network issues or VPN blocking.`);
            } else {
              console.warn(`Network error fetching metadata for "${title}":`, fetchError.message);
            }
            return null;
          }

          if (!res.ok) {
            if (res.status === 429) {
              console.warn('Open Library API rate limit reached. Metadata will be fetched later.');
              return null;
            }
            if (res.status === 504) {
              console.warn(`Open Library API timeout for "${title}". This may be due to network issues or VPN blocking.`);
              return null;
            }
            if (res.status >= 500) {
              console.warn(`Open Library API server error (${res.status}) for "${title}". This may be due to network issues.`);
              return null;
            }
            return null;
          }

          let data;
          try {
            data = await res.json();
          } catch (jsonError) {
            console.warn(`Failed to parse Open Library API response for "${title}":`, jsonError);
            return null;
          }

          // Only editions with art are worth matching; a bare record has no cover to give.
          const withArt = (data && Array.isArray(data.docs) ? data.docs : []).filter(doc => doc && (doc.cover_i || doc.isbn?.[0]));
          const book = pickConfidentCoverMatch(withArt, title, author, doc => ({
            title: doc.title,
            creators: Array.isArray(doc.author_name) ? doc.author_name : [],
          }));
          if (book) {
            const coverArtUrl = book.cover_i
              ? `https://covers.openlibrary.org/b/id/${encodeURIComponent(book.cover_i)}-L.jpg`
              : `https://covers.openlibrary.org/b/isbn/${encodeURIComponent(book.isbn[0])}-L.jpg`;
            const bookYear = book.first_publish_year || book.publish_year?.[0] || null;
            const bookGenres = Array.isArray(book.subject) ? book.subject.slice(0, 3).join(', ') : null;
            return { cover_art_url: coverArtUrl, year: bookYear, genre: bookGenres };
          }
          return null;
        } catch (err) {
          console.error('Error fetching book metadata:', err);
          return null;
        }

      } finally { releasePosterSlot(); }
    })();
    posterFetchQueue.set(cacheKey, pending);
    pending.finally(() => setTimeout(() => {
      if (posterFetchQueue.get(cacheKey) === pending) {
        posterFetchQueue.delete(cacheKey); posterFetchInProgress.delete(cacheKey);
      }
    }, 1000)).catch(() => {});
  }
  try {
    const result = await pending;
    if (!result?.cover_art_url || !current()) return;
    // Year and genre only fill blanks; title and author stay exactly as the member saved them.
    const year = existing?.year ? null : result.year;
    const genre = existing?.genre ? null : result.genre;
    await saveBookMetadata(id, result.cover_art_url, year, genre);
    if (!current()) return;
    displayBookPoster(id, result.cover_art_url, title);
    updateBookRowMetadata(id, null, year, genre);
  } catch (error) { console.error('Error fetching book metadata:', error); }
}

function updateBookRowMetadata(id, author, year, genre) {
  const row = document.querySelector(`#book-poster-${id}`)?.closest('tr');
  if (!row || row === editingRowElement) return;
  syncEditButtonData(row, '.edit-book-btn', {
    bookAuthor: author,
    bookYear: year,
    bookGenre: genre,
  });

  if (author && row.cells[2]) {
    row.cells[2].textContent = author;
  }

  if (year && row.cells[3]) {
    row.cells[3].textContent = year;
  }

  if (genre && row.cells[4]) {
    row.cells[4].textContent = genre;
  }
}

async function saveBookMetadata(id, coverArtUrl, year, genre) {
  try {
    const updateData = { cover_art_url: coverArtUrl };
    if (year) updateData.year = year;
    if (genre) updateData.genre = genre;
    await authenticatedFetch(`${API_BASE}/books/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updateData),
    });
  } catch (err) {
    console.error('Error saving book metadata:', err);
  }
}

async function deleteBook(id) {
  if (!confirm('Are you sure you want to delete this book?')) return;
  const res = await authenticatedFetch(`${API_BASE}/books/${id}`, { method: 'DELETE' });
  if (res.ok) loadBooks();
}

window.enableBookEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.bookId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  const title = btn.dataset.bookTitle || '';
  const author = btn.dataset.bookAuthor || '';
  const year = btn.dataset.bookYear || '';
  const genre = btn.dataset.bookGenre || '';
  const ratingVal = btn.dataset.bookRating || '';
  const read = btn.dataset.bookRead === 'true';
  const review = btn.dataset.bookReview || '';
  const reviewPublic = btn.dataset.bookReviewPublic === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-book-title" value="${escapeHtml(title)}">`;
  row.cells[2].innerHTML = `<input type="text" id="edit-book-author" value="${escapeHtml(author)}">`;
  row.cells[3].innerHTML = `<input type="number" id="edit-book-year" value="${escapeHtml(year)}">`;
  row.cells[4].innerHTML = `<input type="text" id="edit-book-genre" value="${escapeHtml(genre)}">`;
  row.cells[5].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-book-rating" value="${ratingVal}">`;
  row.cells[6].innerHTML = `<input type="checkbox" id="edit-book-read" ${read ? 'checked' : ''}>`;
  row.cells[7].innerHTML = `<textarea id="edit-book-review" class="review-textarea" data-review-quality-input>${escapeHtml(review)}</textarea>${reviewQualityHintHtml('edit-book-review')}`;
  const bookReviewTextarea = document.getElementById('edit-book-review');
  if (bookReviewTextarea) {
    bookReviewTextarea.style.height = 'auto';
    bookReviewTextarea.style.height = Math.max(60, bookReviewTextarea.scrollHeight) + 'px';
    bookReviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(bookReviewTextarea);
  }
  row.cells[8].innerHTML = `<input type="checkbox" id="edit-book-review-public" ${reviewPublic ? 'checked' : ''}>`;
  row.cells[9].innerHTML = `
    <button class="action-btn save-book-btn" data-book-id="${id}" data-was-complete="${read}" data-completion-category="books">Save</button>
    <button class="action-btn cancel-book-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'bookTable');
};

window.saveBookEdit = async function (btn) {
  const id = parseInt(btn.dataset.bookId, 10);
  const title = document.getElementById('edit-book-title').value;
  const author = document.getElementById('edit-book-author').value;
  const year = parseInt(document.getElementById('edit-book-year').value, 10);
  const genre = document.getElementById('edit-book-genre').value;
  const read = document.getElementById('edit-book-read').checked;
  const ratingVal = document.getElementById('edit-book-rating').value;
  const reviewVal = document.getElementById('edit-book-review') ? document.getElementById('edit-book-review').value : '';

  const updateData = { title, author, year };
  updateData.genre = genre || null;
  updateData.read = read;
  updateData.rating = ratingVal === '' ? null : parseFloat(ratingVal);
  if (reviewVal !== undefined) updateData.review = reviewVal;
  const reviewPublicEl = document.getElementById('edit-book-review-public');
  if (reviewPublicEl) updateData.review_public = reviewPublicEl.checked;

  const res = await authenticatedFetch(`${API_BASE}/books/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updateData),
  });

  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && read) openCompletionMoment('books', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('bookTable');
    loadBooks();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelBookEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('bookTable');
  loadBooks();
};

let isLoadingManga = false;

async function loadManga() {
  if (isLoadingManga) {
    return;
  }

  isLoadingManga = true;

  try {
    const search = document.getElementById('mangaSearch').value;
    const sortVal = document.getElementById('mangaSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/manga/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const series = await res.json();
      const tbody = document.querySelector('#mangaTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('mangaCount');
      if (countElem) countElem.textContent = `${res.total} Manga`;
      series.forEach((manga) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td id="manga-poster-${manga.id}"></td>
          <td>${escapeHtml(manga.title)}</td>
          <td>${escapeHtml(manga.author ?? '')}</td>
          <td>${manga.year ?? ''}</td>
          <td>${manga.volumes ?? ''}</td>
          <td>${manga.chapters ?? ''}</td>
          <td>${manga.genre ? escapeHtml(manga.genre) : ''}</td>
          <td>${manga.rating !== null && manga.rating !== undefined ? parseFloat(manga.rating).toFixed(1) + '/10' : ''}</td>
          <td><span class="watched-icon ${manga.read ? 'watched' : 'unwatched'}">${manga.read ? '✓' : '✗'}</span></td>
          <td class="review-cell">${getReviewCellContent(manga.review, manga.title, manga.author || '')}</td>
          <td><span class="watched-icon ${manga.review_public ? 'watched' : 'unwatched'}">${manga.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-manga-btn" data-manga-id="${manga.id}" data-manga-title="${escapeHtml(manga.title)}" data-manga-author="${escapeHtml(manga.author ?? '')}" data-manga-year="${manga.year ?? ''}" data-manga-volumes="${manga.volumes ?? ''}" data-manga-chapters="${manga.chapters ?? ''}" data-manga-genre="${escapeHtml(manga.genre || '')}" data-manga-rating="${manga.rating ?? ''}" data-manga-read="${manga.read}" data-manga-review="${escapeHtml(manga.review || '')}" data-manga-review-public="${manga.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="manga" data-next-up-item-id="${manga.id}">Next up</button>
            <button type="button" class="action-btn" data-progress-category="manga" data-progress-item-id="${manga.id}" data-progress-title="${escapeHtml(manga.title)}">Update progress</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="manga" data-collection-item-id="${manga.id}" data-collection-item-title="${escapeHtml(manga.title)}">Collect</button>
            ${manga.read ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="manga" data-completion-item-id="${manga.id}">Reflect</button>` : ''}
            <button class="action-btn delete-manga-btn" data-manga-id="${manga.id}">Delete</button>
          </td>
        `;
        appendLibraryProgress(tr.cells[1], { ...manga, category: 'manga' }, manga.read);
        tbody.appendChild(tr);
        if (manga.cover_art_url) displayMangaPoster(manga.id, manga.cover_art_url, manga.title);
      });
    }
  } finally {
    isLoadingManga = false;
  }
}

function displayMangaPoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`manga-poster-${id}`);
  if (!cell || !posterUrl) return;
  const altText = title ? `${title} manga cover art` : 'Manga cover art';
  const img = document.createElement('img');
  setLibraryCover(img, posterUrl);
  img.alt = altText;
  img.style.width = '60px';
  img.style.maxHeight = '90px';
  img.style.objectFit = 'cover';
  img.style.borderRadius = '4px';
  img.loading = 'lazy';
  img.onclick = () => showImagePopup(posterUrl, altText);
  cell.innerHTML = '';
  cell.appendChild(img);
}

async function deleteManga(id) {
  if (!confirm('Are you sure you want to delete this manga?')) return;
  const res = await authenticatedFetch(`${API_BASE}/manga/${id}`, { method: 'DELETE' });
  if (res.ok) loadManga();
}

function mangaWholeNumber(value) {
  if (value === '' || value === null || value === undefined) return null;
  const number = parseInt(value, 10);
  return Number.isNaN(number) || number < 0 ? null : number;
}

window.enableMangaEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.mangaId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  const data = btn.dataset;
  const read = data.mangaRead === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-manga-title" value="${escapeHtml(data.mangaTitle || '')}">`;
  row.cells[2].innerHTML = `<input type="text" id="edit-manga-author" value="${escapeHtml(data.mangaAuthor || '')}">`;
  row.cells[3].innerHTML = `<input type="number" min="0" max="9999" id="edit-manga-year" value="${escapeHtml(data.mangaYear || '')}">`;
  row.cells[4].innerHTML = `<input type="number" min="0" id="edit-manga-volumes" value="${escapeHtml(data.mangaVolumes || '')}">`;
  row.cells[5].innerHTML = `<input type="number" min="0" id="edit-manga-chapters" value="${escapeHtml(data.mangaChapters || '')}">`;
  row.cells[6].innerHTML = `<input type="text" id="edit-manga-genre" value="${escapeHtml(data.mangaGenre || '')}">`;
  row.cells[7].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-manga-rating" value="${escapeHtml(data.mangaRating || '')}">`;
  row.cells[8].innerHTML = `<input type="checkbox" id="edit-manga-read" ${read ? 'checked' : ''}>`;
  row.cells[9].innerHTML = `<textarea id="edit-manga-review" class="review-textarea" data-review-quality-input>${escapeHtml(data.mangaReview || '')}</textarea>${reviewQualityHintHtml('edit-manga-review')}`;
  const reviewTextarea = document.getElementById('edit-manga-review');
  if (reviewTextarea) {
    reviewTextarea.style.height = 'auto';
    reviewTextarea.style.height = Math.max(60, reviewTextarea.scrollHeight) + 'px';
    reviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(reviewTextarea);
  }
  row.cells[10].innerHTML = `<input type="checkbox" id="edit-manga-review-public" ${data.mangaReviewPublic === 'true' ? 'checked' : ''}>`;
  row.cells[11].innerHTML = `
    <button class="action-btn save-manga-btn" data-manga-id="${id}" data-was-complete="${read}" data-completion-category="manga">Save</button>
    <button class="action-btn cancel-manga-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'mangaTable');
};

window.saveMangaEdit = async function (btn) {
  const id = parseInt(btn.dataset.mangaId, 10);
  const read = document.getElementById('edit-manga-read').checked;
  const ratingVal = document.getElementById('edit-manga-rating').value;
  const updateData = {
    title: document.getElementById('edit-manga-title').value,
    author: document.getElementById('edit-manga-author').value.trim() || null,
    year: mangaWholeNumber(document.getElementById('edit-manga-year').value),
    volumes: mangaWholeNumber(document.getElementById('edit-manga-volumes').value),
    chapters: mangaWholeNumber(document.getElementById('edit-manga-chapters').value),
    genre: document.getElementById('edit-manga-genre').value || null,
    read,
    rating: ratingVal === '' ? null : parseFloat(ratingVal),
    review: document.getElementById('edit-manga-review')?.value ?? '',
    review_public: document.getElementById('edit-manga-review-public').checked,
  };

  const res = await authenticatedFetch(`${API_BASE}/manga/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updateData),
  });

  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && read) openCompletionMoment('manga', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('mangaTable');
    loadManga();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelMangaEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('mangaTable');
  loadManga();
};

let isLoadingPodcasts = false;
const podcastWholeNumber = value => mangaWholeNumber(value);

async function loadPodcasts() {
  if (isLoadingPodcasts) {
    return;
  }

  isLoadingPodcasts = true;

  try {
    const search = document.getElementById('podcastSearch').value;
    const sortVal = document.getElementById('podcastSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/podcasts/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const shows = await res.json();
      const tbody = document.querySelector('#podcastTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('podcastCount');
      if (countElem) countElem.textContent = `${res.total} ${res.total === 1 ? 'Podcast' : 'Podcasts'}`;
      shows.forEach((podcast) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td id="podcast-poster-${podcast.id}"></td>
          <td>${escapeHtml(podcast.title)}</td>
          <td>${escapeHtml(podcast.host ?? '')}</td>
          <td>${podcast.year ?? ''}</td>
          <td>${podcast.episodes ?? ''}</td>
          <td>${podcast.genre ? escapeHtml(podcast.genre) : ''}</td>
          <td>${podcast.rating !== null && podcast.rating !== undefined ? parseFloat(podcast.rating).toFixed(1) + '/10' : ''}</td>
          <td><span class="watched-icon ${podcast.listened ? 'watched' : 'unwatched'}">${podcast.listened ? '✓' : '✗'}</span></td>
          <td class="review-cell">${getReviewCellContent(podcast.review, podcast.title, podcast.host || '')}</td>
          <td><span class="watched-icon ${podcast.review_public ? 'watched' : 'unwatched'}">${podcast.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-podcast-btn" data-podcast-id="${podcast.id}" data-podcast-title="${escapeHtml(podcast.title)}" data-podcast-host="${escapeHtml(podcast.host ?? '')}" data-podcast-year="${podcast.year ?? ''}" data-podcast-episodes="${podcast.episodes ?? ''}" data-podcast-genre="${escapeHtml(podcast.genre || '')}" data-podcast-rating="${podcast.rating ?? ''}" data-podcast-listened="${podcast.listened}" data-podcast-review="${escapeHtml(podcast.review || '')}" data-podcast-review-public="${podcast.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="podcasts" data-next-up-item-id="${podcast.id}">Next up</button>
            <button type="button" class="action-btn" data-progress-category="podcasts" data-progress-item-id="${podcast.id}" data-progress-title="${escapeHtml(podcast.title)}">Update progress</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="podcasts" data-collection-item-id="${podcast.id}" data-collection-item-title="${escapeHtml(podcast.title)}">Collect</button>
            ${podcast.listened ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="podcasts" data-completion-item-id="${podcast.id}">Reflect</button>` : ''}
            <button class="action-btn delete-podcast-btn" data-podcast-id="${podcast.id}">Delete</button>
          </td>
        `;
        appendLibraryProgress(tr.cells[1], { ...podcast, category: 'podcasts' }, podcast.listened);
        tbody.appendChild(tr);
        if (podcast.cover_art_url) displayPodcastPoster(podcast.id, podcast.cover_art_url, podcast.title);
      });
    }
  } finally {
    isLoadingPodcasts = false;
  }
}

function displayPodcastPoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`podcast-poster-${id}`);
  if (!cell || !posterUrl) return;
  const altText = title ? `${title} podcast cover art` : 'Podcast cover art';
  const img = document.createElement('img');
  setLibraryCover(img, posterUrl);
  img.alt = altText;
  img.style.width = '60px';
  img.style.maxHeight = '90px';
  img.style.objectFit = 'cover';
  img.style.borderRadius = '4px';
  img.loading = 'lazy';
  img.onclick = () => showImagePopup(posterUrl, altText);
  cell.innerHTML = '';
  cell.appendChild(img);
}

async function deletePodcast(id) {
  if (!confirm('Are you sure you want to delete this podcast?')) return;
  const res = await authenticatedFetch(`${API_BASE}/podcasts/${id}`, { method: 'DELETE' });
  if (res.ok) loadPodcasts();
}

window.enablePodcastEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.podcastId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  const data = btn.dataset;
  const listened = data.podcastListened === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-podcast-title" value="${escapeHtml(data.podcastTitle || '')}">`;
  row.cells[2].innerHTML = `<input type="text" id="edit-podcast-host" value="${escapeHtml(data.podcastHost || '')}">`;
  row.cells[3].innerHTML = `<input type="number" min="0" max="9999" id="edit-podcast-year" value="${escapeHtml(data.podcastYear || '')}">`;
  row.cells[4].innerHTML = `<input type="number" min="0" id="edit-podcast-episodes" value="${escapeHtml(data.podcastEpisodes || '')}">`;
  row.cells[5].innerHTML = `<input type="text" id="edit-podcast-genre" value="${escapeHtml(data.podcastGenre || '')}">`;
  row.cells[6].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-podcast-rating" value="${escapeHtml(data.podcastRating || '')}">`;
  row.cells[7].innerHTML = `<input type="checkbox" id="edit-podcast-listened" ${listened ? 'checked' : ''}>`;
  row.cells[8].innerHTML = `<textarea id="edit-podcast-review" class="review-textarea" data-review-quality-input>${escapeHtml(data.podcastReview || '')}</textarea>${reviewQualityHintHtml('edit-podcast-review')}`;
  const reviewTextarea = document.getElementById('edit-podcast-review');
  if (reviewTextarea) {
    reviewTextarea.style.height = 'auto';
    reviewTextarea.style.height = Math.max(60, reviewTextarea.scrollHeight) + 'px';
    reviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(reviewTextarea);
  }
  row.cells[9].innerHTML = `<input type="checkbox" id="edit-podcast-review-public" ${data.podcastReviewPublic === 'true' ? 'checked' : ''}>`;
  row.cells[10].innerHTML = `
    <button class="action-btn save-podcast-btn" data-podcast-id="${id}" data-was-complete="${listened}" data-completion-category="podcasts">Save</button>
    <button class="action-btn cancel-podcast-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'podcastTable');
};

window.savePodcastEdit = async function (btn) {
  const id = parseInt(btn.dataset.podcastId, 10);
  const listened = document.getElementById('edit-podcast-listened').checked;
  const ratingVal = document.getElementById('edit-podcast-rating').value;
  const updateData = {
    title: document.getElementById('edit-podcast-title').value,
    host: document.getElementById('edit-podcast-host').value.trim() || null,
    year: podcastWholeNumber(document.getElementById('edit-podcast-year').value),
    episodes: podcastWholeNumber(document.getElementById('edit-podcast-episodes').value),
    genre: document.getElementById('edit-podcast-genre').value || null,
    listened,
    rating: ratingVal === '' ? null : parseFloat(ratingVal),
    review: document.getElementById('edit-podcast-review')?.value ?? '',
    review_public: document.getElementById('edit-podcast-review-public').checked,
  };

  const res = await authenticatedFetch(`${API_BASE}/podcasts/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updateData),
  });

  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && listened) openCompletionMoment('podcasts', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('podcastTable');
    loadPodcasts();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelPodcastEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('podcastTable');
  loadPodcasts();
};

let isLoadingAudiobooks = false;
// Hours as typed ("16.25"), kept to two decimals; blank or invalid means unknown.
const audiobookHours = (value) => {
  const text = String(value ?? '').trim();
  if (!text) return null;
  const hours = Number(text);
  return Number.isFinite(hours) && hours >= 0 && hours <= 1000 ? Math.round(hours * 100) / 100 : null;
};
const formatAudiobookLength = (hours) => {
  if (hours === null || hours === undefined || hours === '') return '';
  const total = Math.round(Number(hours) * 60);
  if (!Number.isFinite(total) || total <= 0) return '';
  const h = Math.floor(total / 60);
  const m = total % 60;
  if (!h) return `${m} min`;
  return m ? `${h} hr ${m} min` : `${h} hr`;
};

async function loadAudiobooks() {
  if (isLoadingAudiobooks) {
    return;
  }

  isLoadingAudiobooks = true;

  try {
    const search = document.getElementById('audiobookSearch').value;
    const sortVal = document.getElementById('audiobookSort').value;
    let sortField = '';
    let order = '';
    if (sortVal) {
      const parts = sortVal.split('-');
      sortField = parts[0];
      order = parts[1] || '';
    }
    let url = `${API_BASE}/audiobooks/?`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    if (sortField) url += `sort_by=${encodeURIComponent(sortField)}&`;
    if (order) url += `order=${encodeURIComponent(order)}`;
    const res = await fetchLibraryPage(url);
    if (res.ok) {
      const audiobooks = await res.json();
      const tbody = document.querySelector('#audiobookTable tbody');
      tbody.innerHTML = '';
      const countElem = document.getElementById('audiobookCount');
      if (countElem) countElem.textContent = `${res.total} ${res.total === 1 ? 'Audiobook' : 'Audiobooks'}`;
      audiobooks.forEach((audiobook) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td id="audiobook-poster-${audiobook.id}"></td>
          <td>${escapeHtml(audiobook.title)}</td>
          <td>${escapeHtml(audiobook.author ?? '')}</td>
          <td>${escapeHtml(audiobook.narrator ?? '')}</td>
          <td>${audiobook.year ?? ''}</td>
          <td>${escapeHtml(formatAudiobookLength(audiobook.length_hours))}</td>
          <td>${audiobook.genre ? escapeHtml(audiobook.genre) : ''}</td>
          <td>${audiobook.rating !== null && audiobook.rating !== undefined ? parseFloat(audiobook.rating).toFixed(1) + '/10' : ''}</td>
          <td><span class="watched-icon ${audiobook.listened ? 'watched' : 'unwatched'}">${audiobook.listened ? '✓' : '✗'}</span></td>
          <td class="review-cell">${getReviewCellContent(audiobook.review, audiobook.title, audiobook.author || '')}</td>
          <td><span class="watched-icon ${audiobook.review_public ? 'watched' : 'unwatched'}">${audiobook.review_public ? '✓' : '✗'}</span></td>
          <td>
            <button class="action-btn edit-audiobook-btn" data-audiobook-id="${audiobook.id}" data-audiobook-title="${escapeHtml(audiobook.title)}" data-audiobook-author="${escapeHtml(audiobook.author ?? '')}" data-audiobook-narrator="${escapeHtml(audiobook.narrator ?? '')}" data-audiobook-year="${audiobook.year ?? ''}" data-audiobook-length="${audiobook.length_hours ?? ''}" data-audiobook-genre="${escapeHtml(audiobook.genre || '')}" data-audiobook-rating="${audiobook.rating ?? ''}" data-audiobook-listened="${audiobook.listened}" data-audiobook-review="${escapeHtml(audiobook.review || '')}" data-audiobook-review-public="${audiobook.review_public || false}">Edit</button>
            <button type="button" class="action-btn" data-action="add-next-up" data-next-up-category="audiobooks" data-next-up-item-id="${audiobook.id}">Next up</button>
            <button type="button" class="action-btn" data-progress-category="audiobooks" data-progress-item-id="${audiobook.id}" data-progress-title="${escapeHtml(audiobook.title)}">Update progress</button>
            <button type="button" class="action-btn" data-action="open-collection-picker" data-collection-category="audiobooks" data-collection-item-id="${audiobook.id}" data-collection-item-title="${escapeHtml(audiobook.title)}">Collect</button>
            ${audiobook.listened ? `<button type="button" class="action-btn" data-action="begin-completion-ritual" data-completion-category="audiobooks" data-completion-item-id="${audiobook.id}">Reflect</button>` : ''}
            <button class="action-btn delete-audiobook-btn" data-audiobook-id="${audiobook.id}">Delete</button>
          </td>
        `;
        appendLibraryProgress(tr.cells[1], { ...audiobook, category: 'audiobooks' }, audiobook.listened);
        tbody.appendChild(tr);
        if (audiobook.cover_art_url) displayAudiobookPoster(audiobook.id, audiobook.cover_art_url, audiobook.title);
      });
    }
  } finally {
    isLoadingAudiobooks = false;
  }
}

function displayAudiobookPoster(id, posterUrl, title = null) {
  const cell = document.getElementById(`audiobook-poster-${id}`);
  if (!cell || !posterUrl) return;
  const altText = title ? `${title} audiobook cover art` : 'Audiobook cover art';
  const img = document.createElement('img');
  setLibraryCover(img, posterUrl);
  img.alt = altText;
  img.style.width = '60px';
  img.style.maxHeight = '90px';
  img.style.objectFit = 'cover';
  img.style.borderRadius = '4px';
  img.loading = 'lazy';
  img.onclick = () => showImagePopup(posterUrl, altText);
  cell.innerHTML = '';
  cell.appendChild(img);
}

async function deleteAudiobook(id) {
  if (!confirm('Are you sure you want to delete this audiobook?')) return;
  const res = await authenticatedFetch(`${API_BASE}/audiobooks/${id}`, { method: 'DELETE' });
  if (res.ok) loadAudiobooks();
}

window.enableAudiobookEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.audiobookId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  const data = btn.dataset;
  const listened = data.audiobookListened === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-audiobook-title" value="${escapeHtml(data.audiobookTitle || '')}">`;
  row.cells[2].innerHTML = `<input type="text" id="edit-audiobook-author" value="${escapeHtml(data.audiobookAuthor || '')}">`;
  row.cells[3].innerHTML = `<input type="text" id="edit-audiobook-narrator" value="${escapeHtml(data.audiobookNarrator || '')}">`;
  row.cells[4].innerHTML = `<input type="number" min="0" max="9999" id="edit-audiobook-year" value="${escapeHtml(data.audiobookYear || '')}">`;
  row.cells[5].innerHTML = `<input type="number" min="0" max="1000" step="0.01" id="edit-audiobook-length" aria-label="Length in hours" value="${escapeHtml(data.audiobookLength || '')}">`;
  row.cells[6].innerHTML = `<input type="text" id="edit-audiobook-genre" value="${escapeHtml(data.audiobookGenre || '')}">`;
  row.cells[7].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-audiobook-rating" value="${escapeHtml(data.audiobookRating || '')}">`;
  row.cells[8].innerHTML = `<input type="checkbox" id="edit-audiobook-listened" ${listened ? 'checked' : ''}>`;
  row.cells[9].innerHTML = `<textarea id="edit-audiobook-review" class="review-textarea" data-review-quality-input>${escapeHtml(data.audiobookReview || '')}</textarea>${reviewQualityHintHtml('edit-audiobook-review')}`;
  const reviewTextarea = document.getElementById('edit-audiobook-review');
  if (reviewTextarea) {
    reviewTextarea.style.height = 'auto';
    reviewTextarea.style.height = Math.max(60, reviewTextarea.scrollHeight) + 'px';
    reviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(reviewTextarea);
  }
  row.cells[10].innerHTML = `<input type="checkbox" id="edit-audiobook-review-public" ${data.audiobookReviewPublic === 'true' ? 'checked' : ''}>`;
  row.cells[11].innerHTML = `
    <button class="action-btn save-audiobook-btn" data-audiobook-id="${id}" data-was-complete="${listened}" data-completion-category="audiobooks">Save</button>
    <button class="action-btn cancel-audiobook-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'audiobookTable');
};

window.saveAudiobookEdit = async function (btn) {
  const id = parseInt(btn.dataset.audiobookId, 10);
  const listened = document.getElementById('edit-audiobook-listened').checked;
  const ratingVal = document.getElementById('edit-audiobook-rating').value;
  const updateData = {
    title: document.getElementById('edit-audiobook-title').value,
    author: document.getElementById('edit-audiobook-author').value.trim() || null,
    narrator: document.getElementById('edit-audiobook-narrator').value.trim() || null,
    year: mangaWholeNumber(document.getElementById('edit-audiobook-year').value),
    length_hours: audiobookHours(document.getElementById('edit-audiobook-length').value),
    genre: document.getElementById('edit-audiobook-genre').value || null,
    listened,
    rating: ratingVal === '' ? null : parseFloat(ratingVal),
    review: document.getElementById('edit-audiobook-review')?.value ?? '',
    review_public: document.getElementById('edit-audiobook-review-public').checked,
  };

  const res = await authenticatedFetch(`${API_BASE}/audiobooks/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updateData),
  });

  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && listened) openCompletionMoment('audiobooks', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('audiobookTable');
    loadAudiobooks();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelAudiobookEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('audiobookTable');
  loadAudiobooks();
};

async function deleteAnime(id) {
  if (!confirm('Are you sure you want to delete this anime?')) return;
  const res = await authenticatedFetch(`${API_BASE}/anime/${id}`, { method: 'DELETE' });
  if (res.ok) loadAnime();
}

window.enableAnimeEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.animeId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  // Read data from dataset (browsers handle this securely)
  const title = btn.dataset.animeTitle || '';
  const year = btn.dataset.animeYear || '';
  const seasons = btn.dataset.animeSeasons || '';
  const episodes = btn.dataset.animeEpisodes || '';
  const ratingVal = btn.dataset.animeRating || '';
  const watched = btn.dataset.animeWatched === 'true';
  const review = btn.dataset.animeReview || '';
  const reviewPublic = btn.dataset.animeReviewPublic === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-anime-title" value="${escapeHtml(title)}">`;
  row.cells[2].innerHTML = `<input type="number" id="edit-anime-year" value="${escapeHtml(year)}">`;
  row.cells[3].innerHTML = `<input type="number" id="edit-anime-seasons" value="${escapeHtml(seasons)}">`;
  row.cells[4].innerHTML = `<input type="number" id="edit-anime-episodes" value="${escapeHtml(episodes)}">`;
  row.cells[5].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-anime-rating" value="${escapeHtml(ratingVal)}">`;
  row.cells[6].innerHTML = `<input type="checkbox" id="edit-anime-watched" ${watched ? 'checked' : ''}>`;
  row.cells[7].innerHTML = `<textarea id="edit-anime-review" class="review-textarea" data-review-quality-input>${escapeHtml(review)}</textarea>${reviewQualityHintHtml('edit-anime-review')}`;
  const animeReviewTextarea = document.getElementById('edit-anime-review');
  if (animeReviewTextarea) {
    animeReviewTextarea.style.height = 'auto';
    animeReviewTextarea.style.height = Math.max(60, animeReviewTextarea.scrollHeight) + 'px';
    animeReviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(animeReviewTextarea);
  }
  row.cells[9].innerHTML = `<input type="checkbox" id="edit-anime-review-public" ${reviewPublic ? 'checked' : ''}>`;
  row.cells[10].innerHTML = `
    <button class="action-btn save-anime-btn" data-anime-id="${id}" data-was-complete="${watched}" data-completion-category="anime">Save</button>
    <button class="action-btn cancel-anime-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'animeTable');
};

window.saveAnimeEdit = async function (btn) {
  const id = parseInt(btn.dataset.animeId, 10);
  if (editingRowId !== id) return;
  const updated = {
    title: document.getElementById('edit-anime-title').value,
    year: parseInt(document.getElementById('edit-anime-year').value, 10),
    watched: document.getElementById('edit-anime-watched').checked,
  };
  const seasonsVal = document.getElementById('edit-anime-seasons').value;
  updated.seasons = seasonsVal === '' ? null : parseInt(seasonsVal, 10);
  const episodesVal = document.getElementById('edit-anime-episodes').value;
  updated.episodes = episodesVal === '' ? null : parseInt(episodesVal, 10);
  const ratingVal = document.getElementById('edit-anime-rating').value;
  updated.rating = ratingVal === '' ? null : parseFloat(ratingVal);
  const reviewVal = document.getElementById('edit-anime-review') ? document.getElementById('edit-anime-review').value : '';
  if (reviewVal !== undefined) updated.review = reviewVal;
  const reviewPublicEl = document.getElementById('edit-anime-review-public');
  if (reviewPublicEl) updated.review_public = reviewPublicEl.checked;
  const res = await authenticatedFetch(`${API_BASE}/anime/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updated),
  });
  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && updated.watched) openCompletionMoment('anime', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('animeTable');
    loadAnime();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelAnimeEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('animeTable');
  loadAnime();
};

async function deleteTVShow(id) {
  if (!confirm('Are you sure you want to delete this TV show?')) return;
  const res = await authenticatedFetch(`${API_BASE}/tv-shows/${id}`, { method: 'DELETE' });
  if (res.ok) loadTVShows();
}

window.enableTVEdit = function (btn) {
  if (editingRowId !== null) return;
  const id = parseInt(btn.dataset.tvId, 10);
  editingRowId = id;
  const row = btn.closest('tr');
  editingRowElement = row;
  // Read data from dataset (browsers handle this securely)
  const title = btn.dataset.tvTitle || '';
  const year = btn.dataset.tvYear || '';
  const seasons = btn.dataset.tvSeasons || '';
  const episodes = btn.dataset.tvEpisodes || '';
  const ratingVal = btn.dataset.tvRating || '';
  const watched = btn.dataset.tvWatched === 'true';
  const review = btn.dataset.tvReview || '';
  const reviewPublic = btn.dataset.tvReviewPublic === 'true';
  row.cells[1].innerHTML = `<input type="text" id="edit-tv-title" value="${escapeHtml(title)}">`;
  row.cells[2].innerHTML = `<input type="number" id="edit-tv-year" value="${escapeHtml(year)}">`;
  row.cells[3].innerHTML = `<input type="number" id="edit-tv-seasons" value="${escapeHtml(seasons)}">`;
  row.cells[4].innerHTML = `<input type="number" id="edit-tv-episodes" value="${escapeHtml(episodes)}">`;
  row.cells[5].innerHTML = `<input type="number" min="0" max="10" step="0.1" id="edit-tv-rating" value="${escapeHtml(ratingVal)}">`;
  row.cells[6].innerHTML = `<input type="checkbox" id="edit-tv-watched" ${watched ? 'checked' : ''}>`;
  row.cells[7].innerHTML = `<textarea id="edit-tv-review" class="review-textarea" data-review-quality-input>${escapeHtml(review)}</textarea>${reviewQualityHintHtml('edit-tv-review')}`;
  const tvReviewTextarea = document.getElementById('edit-tv-review');
  if (tvReviewTextarea) {
    tvReviewTextarea.style.height = 'auto';
    tvReviewTextarea.style.height = Math.max(60, tvReviewTextarea.scrollHeight) + 'px';
    tvReviewTextarea.addEventListener('input', function () {
      this.style.height = 'auto';
      this.style.height = Math.max(60, this.scrollHeight) + 'px';
    });
    setupReviewQualityCounter(tvReviewTextarea);
  }
  row.cells[9].innerHTML = `<input type="checkbox" id="edit-tv-review-public" ${reviewPublic ? 'checked' : ''}>`;
  row.cells[10].innerHTML = `
    <button class="action-btn save-tv-btn" data-tv-id="${id}" data-was-complete="${watched}" data-completion-category="tv-shows">Save</button>
    <button class="action-btn cancel-tv-btn">Cancel</button>
  `;
  disableOtherRowButtons(row, 'tvShowTable');
};

window.saveTVEdit = async function (btn) {
  const id = parseInt(btn.dataset.tvId, 10);
  if (editingRowId !== id) return;
  const updated = {
    title: document.getElementById('edit-tv-title').value,
    year: parseInt(document.getElementById('edit-tv-year').value, 10),
    watched: document.getElementById('edit-tv-watched').checked,
  };
  const seasonsVal = document.getElementById('edit-tv-seasons').value;
  updated.seasons = seasonsVal === '' ? null : parseInt(seasonsVal, 10);
  const episodesVal = document.getElementById('edit-tv-episodes').value;
  updated.episodes = episodesVal === '' ? null : parseInt(episodesVal, 10);
  const ratingVal = document.getElementById('edit-tv-rating').value;
  updated.rating = ratingVal === '' ? null : parseFloat(ratingVal);
  const reviewVal = document.getElementById('edit-tv-review') ? document.getElementById('edit-tv-review').value : '';
  if (reviewVal !== undefined) updated.review = reviewVal;
  const reviewPublicEl = document.getElementById('edit-tv-review-public');
  if (reviewPublicEl) updated.review_public = reviewPublicEl.checked;
  const res = await authenticatedFetch(`${API_BASE}/tv-shows/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updated),
  });
  if (res.ok) {
    if (btn.dataset.wasComplete !== 'true' && updated.watched) openCompletionMoment('tv-shows', id);
    editingRowId = null;
    editingRowElement = null;
    enableAllRowButtons('tvShowTable');
    loadTVShows();
  } else {
    await showLibrarySaveError(res);
  }
};

window.cancelTVEdit = function () {
  editingRowId = null;
  editingRowElement = null;
  enableAllRowButtons('tvShowTable');
  loadTVShows();
};

// @lazy-chunk lazy/metadata-movie.js
document.getElementById('searchMovieBtn').onclick = searchMovieMetadata;

document.getElementById('movieTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchMovieMetadata();
  }
});

// @lazy-chunk lazy/metadata-tv-anime-games.js
document.getElementById('searchTVShowBtn').onclick = searchTVShowMetadata;
document.getElementById('searchAnimeBtn').onclick = searchAnimeMetadata;
document.getElementById('searchVideoGameBtn').onclick = searchVideoGameMetadata;

document.getElementById('tvTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchTVShowMetadata();
  }
});

document.getElementById('animeTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchAnimeMetadata();
  }
});

document.getElementById('videoGameTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchVideoGameMetadata();
  }
});

// Every other way to add a title (the start page, picks, guides, Add anything) says when it is
// already in the library. The add forms saved a second copy without a word, and the copy then
// counted twice in stats, badges and the year recap. Say so once; pressing Add again saves it anyway.
function libraryTitleKey(value) {
  return String(value || '').toLowerCase().replace(/\s+/g, ' ').trim();
}

function libraryItemYear(item) {
  if (Number.isInteger(item?.year)) return item.year;
  const fromDate = parseInt(String(item?.release_date || '').slice(0, 4), 10);
  return Number.isInteger(fromDate) && fromDate > 0 ? fromDate : null;
}

async function confirmNotAlreadyInLibrary(form, endpoint, title, year, noun, status) {
  const wanted = libraryTitleKey(title);
  const wantedYear = Number.isInteger(year) && year > 0 ? year : null;
  const key = `${wanted}|${wantedYear ?? ''}`;
  if (!form || !wanted) return true;
  if (form.dataset.duplicateOk === key) {
    delete form.dataset.duplicateOk;
    return true;
  }
  let items = [];
  try {
    const response = await authenticatedFetch(`${API_BASE}${endpoint}?search=${encodeURIComponent(title)}`);
    if (!response || !response.ok) return true;
    const data = await response.json();
    items = Array.isArray(data) ? data : [];
  } catch (error) {
    return true; // the save itself reports a lost connection or an expired session
  }
  const match = items.find(item => {
    if (libraryTitleKey(item?.title) !== wanted) return false;
    const itemYear = libraryItemYear(item);
    return wantedYear === null || itemYear === null || itemYear === wantedYear;
  });
  if (!match) return true;
  form.dataset.duplicateOk = key;
  const matchYear = libraryItemYear(match);
  const message = `${match.title}${matchYear ? ` (${matchYear})` : ''} is already in your ${noun}. Press Add again if you want a second copy.`;
  if (status) status.textContent = message;
  else showNotice(message);
  return false;
}

document.getElementById('addMovieForm').onsubmit = async function (e) {
  e.preventDefault();
  const titleInput = document.getElementById('movieTitle');
  const directorInput = document.getElementById('movieDirector');
  const yearInput = document.getElementById('movieYear');
  
  const title = titleInput.value.trim();
  if (!title) {
    showNotice('Please enter a movie title.');
    return;
  }
  
  const director = directorInput.value.trim();
  if (!director) {
    showNotice('Please enter a director or click "Search" to auto-fill movie information.');
    return;
  }
  
  const yearVal = yearInput.value.trim();
  if (!yearVal) {
    showNotice('Please enter a year or click "Search" to auto-fill movie information.');
    return;
  }
  
  const year = parseInt(yearVal, 10);
  if (isNaN(year) || year < 0) {
    showNotice('Please enter a valid year.');
    return;
  }
  
  const movie = {
    title: title,
    director: director,
    year: year,
    watched: document.getElementById('movieWatched').checked,
    review_public: document.getElementById('movieReviewPublic').checked,
  };
  
  const ratingVal = document.getElementById('movieRating').value;
  if (ratingVal) movie.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('movieReview').value;
  if (reviewVal) movie.review = reviewVal;
  
  if (titleInput.dataset.posterUrl) {
    movie.poster_url = titleInput.dataset.posterUrl;
  }
  
  if (typeof confirmNotAlreadyInLibrary === 'function'
    && !(await confirmNotAlreadyInLibrary(document.getElementById('addMovieForm'), '/movies/', title, year, 'movies', null))) return;
  const response = await authenticatedFetch(`${API_BASE}/movies/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(movie),
  });
  if (response.ok) {
    document.getElementById('addMovieForm').reset();
    if (titleInput.dataset.posterUrl) {
      delete titleInput.dataset.posterUrl;
    }
    loadMovies();
  } else {
    const errorData = await response.json().catch(() => ({}));
    showNotice(apiErrorText(errorData, 'Could not add that movie. Please try again.'));
  }
};

document.getElementById('addTVShowForm').onsubmit = async function (e) {
  e.preventDefault();
  const titleInput = document.getElementById('tvTitle');
  const yearInput = document.getElementById('tvYear');
  
  const title = titleInput.value.trim();
  if (!title) {
    showNotice('Please enter a TV show title.');
    return;
  }
  
  const yearVal = yearInput.value.trim();
  if (!yearVal) {
    showNotice('Please enter a year or click "Search" to auto-fill TV show information.');
    return;
  }
  
  const year = parseInt(yearVal, 10);
  if (isNaN(year) || year < 0) {
    showNotice('Please enter a valid year.');
    return;
  }
  
  const tvShow = {
    title: title,
    year: year,
    watched: document.getElementById('tvWatched').checked,
    review_public: document.getElementById('tvReviewPublic').checked,
  };
  
  const seasonsVal = document.getElementById('tvSeasons').value;
  if (seasonsVal) tvShow.seasons = parseInt(seasonsVal, 10);
  const episodesVal = document.getElementById('tvEpisodes').value;
  if (episodesVal) tvShow.episodes = parseInt(episodesVal, 10);
  const ratingVal = document.getElementById('tvRating').value;
  if (ratingVal) tvShow.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('tvReview').value;
  if (reviewVal) tvShow.review = reviewVal;
  
  if (titleInput.dataset.posterUrl) {
    tvShow.poster_url = titleInput.dataset.posterUrl;
  }
  
  if (typeof confirmNotAlreadyInLibrary === 'function'
    && !(await confirmNotAlreadyInLibrary(document.getElementById('addTVShowForm'), '/tv-shows/', title, year, 'TV shows', null))) return;
  const response = await authenticatedFetch(`${API_BASE}/tv-shows/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(tvShow),
  });
  if (response.ok) {
    document.getElementById('addTVShowForm').reset();
    if (titleInput.dataset.posterUrl) {
      delete titleInput.dataset.posterUrl;
    }
    loadTVShows();
    if (!tvShow.watched) window.OmniStayPosted?.afterSave('tv-shows', title);
  } else {
    const errorData = await response.json().catch(() => ({}));
    showNotice(apiErrorText(errorData, 'Could not add that TV show. Please try again.'));
  }
};

document.getElementById('addAnimeForm').onsubmit = async function (e) {
  e.preventDefault();
  const titleInput = document.getElementById('animeTitle');
  const yearInput = document.getElementById('animeYear');
  
  const title = titleInput.value.trim();
  if (!title) {
    showNotice('Please enter an anime title.');
    return;
  }
  
  const yearVal = yearInput.value.trim();
  if (!yearVal) {
    showNotice('Please enter a year or click "Search" to auto-fill anime information.');
    return;
  }
  
  const year = parseInt(yearVal, 10);
  if (isNaN(year) || year < 0) {
    showNotice('Please enter a valid year.');
    return;
  }
  
  const anime = {
    title: title,
    year: year,
    watched: document.getElementById('animeWatched').checked,
    review_public: document.getElementById('animeReviewPublic').checked,
  };
  
  const seasonsVal = document.getElementById('animeSeasons').value;
  if (seasonsVal) anime.seasons = parseInt(seasonsVal, 10);
  const episodesVal = document.getElementById('animeEpisodes').value;
  if (episodesVal) anime.episodes = parseInt(episodesVal, 10);
  const ratingVal = document.getElementById('animeRating').value;
  if (ratingVal) anime.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('animeReview').value;
  if (reviewVal) anime.review = reviewVal;
  
  if (titleInput.dataset.posterUrl) {
    anime.poster_url = titleInput.dataset.posterUrl;
  }
  
  if (typeof confirmNotAlreadyInLibrary === 'function'
    && !(await confirmNotAlreadyInLibrary(document.getElementById('addAnimeForm'), '/anime/', title, year, 'anime', null))) return;
  const response = await authenticatedFetch(`${API_BASE}/anime/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(anime),
  });
  if (response.ok) {
    document.getElementById('addAnimeForm').reset();
    if (titleInput.dataset.posterUrl) {
      delete titleInput.dataset.posterUrl;
    }
    toggleCollapsible('animeForm');
    loadAnime();
    if (!anime.watched) window.OmniStayPosted?.afterSave('anime', title);
  } else {
    const errorData = await response.json().catch(() => ({}));
    showNotice(apiErrorText(errorData, 'Could not add that anime. Please try again.'));
  }
};

document.getElementById('addVideoGameForm').onsubmit = async function (e) {
  e.preventDefault();
  const titleInput = document.getElementById('videoGameTitle');
  
  const title = titleInput.value.trim();
  if (!title) {
    showNotice('Please enter a video game title.');
    return;
  }
  
  const videoGame = {
    title: title,
    played: document.getElementById('videoGamePlayed').checked,
    review_public: document.getElementById('videoGameReviewPublic').checked,
  };
  
  const genresVal = document.getElementById('videoGameGenres').value;
  if (genresVal) videoGame.genres = genresVal;
  const ratingVal = document.getElementById('videoGameRating').value;
  if (ratingVal) videoGame.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('videoGameReview').value;
  if (reviewVal) videoGame.review = reviewVal;
  
  if (titleInput.dataset.releaseDate) {
    videoGame.release_date = titleInput.dataset.releaseDate;
  }
  if (titleInput.dataset.coverArtUrl) {
    videoGame.cover_art_url = titleInput.dataset.coverArtUrl;
  }
  if (titleInput.dataset.rawgLink) {
    videoGame.rawg_link = titleInput.dataset.rawgLink;
  }
  
  if (typeof confirmNotAlreadyInLibrary === 'function'
    && !(await confirmNotAlreadyInLibrary(document.getElementById('addVideoGameForm'), '/video-games/', title, libraryItemYear(videoGame), 'games', null))) return;
  const response = await authenticatedFetch(`${API_BASE}/video-games/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(videoGame),
  });
  if (response.ok) {
    document.getElementById('addVideoGameForm').reset();
    if (titleInput.dataset.releaseDate) {
      delete titleInput.dataset.releaseDate;
    }
    if (titleInput.dataset.coverArtUrl) {
      delete titleInput.dataset.coverArtUrl;
    }
    if (titleInput.dataset.rawgLink) {
      delete titleInput.dataset.rawgLink;
    }
    toggleCollapsible('videoGameForm');
    loadVideoGames();
  } else {
    const errorData = await response.json().catch(() => ({}));
    showNotice(apiErrorText(errorData, 'Could not add that video game. Please try again.'));
  }
};

// @lazy-chunk lazy/metadata-music.js
document.getElementById('searchMusicBtn').onclick = searchMusicMetadata;

document.getElementById('musicTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchMusicMetadata();
  }
});

document.getElementById('addMusicForm').onsubmit = async function (e) {
  e.preventDefault();
  const titleInput = document.getElementById('musicTitle');
  const artistInput = document.getElementById('musicArtist');
  const yearInput = document.getElementById('musicYear');
  
  const title = titleInput.value.trim();
  if (!title) {
    showNotice('Please enter a music title.');
    return;
  }
  
  const artist = artistInput.value.trim();
  if (!artist) {
    showNotice('Please enter an artist or click "Search" to auto-fill music information.');
    return;
  }
  
  const yearVal = yearInput.value.trim();
  if (!yearVal) {
    showNotice('Please enter a year or click "Search" to auto-fill music information.');
    return;
  }
  
  const year = parseInt(yearVal, 10);
  if (isNaN(year) || year < 0) {
    showNotice('Please enter a valid year.');
    return;
  }
  
  const music = {
    title: title,
    artist: artist,
    year: year,
    listened: document.getElementById('musicListened').checked,
    review_public: document.getElementById('musicReviewPublic').checked,
  };
  
  const genreVal = document.getElementById('musicGenre').value;
  if (genreVal) music.genre = genreVal;
  const ratingVal = document.getElementById('musicRating').value;
  if (ratingVal) music.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('musicReview').value;
  if (reviewVal) music.review = reviewVal;
  
  if (titleInput.dataset.coverArtUrl) {
    music.cover_art_url = titleInput.dataset.coverArtUrl;
  }
  
  if (typeof confirmNotAlreadyInLibrary === 'function'
    && !(await confirmNotAlreadyInLibrary(document.getElementById('addMusicForm'), '/music/', title, year, 'music', null))) return;
  const response = await authenticatedFetch(`${API_BASE}/music/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(music),
  });
  if (response.ok) {
    document.getElementById('addMusicForm').reset();
    if (titleInput.dataset.coverArtUrl) {
      delete titleInput.dataset.coverArtUrl;
    }
    toggleCollapsible('musicForm');
    loadMusic();
  } else {
    const errorData = await response.json().catch(() => ({}));
    showNotice(apiErrorText(errorData, 'Could not add that album. Please try again.'));
  }
};

// @lazy-chunk lazy/metadata-books.js
document.getElementById('searchBookBtn').onclick = searchBookMetadata;

document.getElementById('bookTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchBookMetadata();
  }
});

document.getElementById('addBookForm').onsubmit = async function (e) {
  e.preventDefault();
  const form = document.getElementById('addBookForm');
  if (form.dataset.saving === 'true') return;
  let status = document.getElementById('bookSaveStatus');
  if (!status) {
    status = document.createElement('p');
    status.id = 'bookSaveStatus';
    status.setAttribute('role', 'status');
    form.appendChild(status);
  }
  status.textContent = '';
  const titleInput = document.getElementById('bookTitle');
  const authorInput = document.getElementById('bookAuthor');
  const yearInput = document.getElementById('bookYear');
  
  const title = titleInput.value.trim();
  if (!title) {
    status.textContent = 'Please enter a book title.';
    titleInput.focus();
    return;
  }
  
  const author = authorInput.value.trim();
  if (!author) {
    status.textContent = 'Please enter an author or click "Search" to auto-fill book information.';
    authorInput.focus();
    return;
  }
  
  const yearVal = yearInput.value.trim();
  if (!yearVal) {
    status.textContent = 'Please enter a year or click "Search" to auto-fill book information.';
    yearInput.focus();
    return;
  }
  
  const year = parseInt(yearVal, 10);
  if (isNaN(year) || year < 0) {
    status.textContent = 'Please enter a valid year.';
    yearInput.focus();
    return;
  }
  
  const book = {
    title: title,
    author: author,
    year: year,
    read: document.getElementById('bookRead').checked,
    review_public: document.getElementById('bookReviewPublic').checked,
  };
  
  const genreVal = document.getElementById('bookGenre').value;
  if (genreVal) book.genre = genreVal;
  const ratingVal = document.getElementById('bookRating').value;
  if (ratingVal) book.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('bookReview').value;
  if (reviewVal) book.review = reviewVal;
  
  if (titleInput.dataset.coverArtUrl) {
    book.cover_art_url = titleInput.dataset.coverArtUrl;
  }
  
  form.dataset.saving = 'true';
  const submit = form.querySelector('button[type="submit"]');
  if (submit) submit.disabled = true;
  status.textContent = 'Saving your book…';
  try {
    if (typeof confirmNotAlreadyInLibrary === 'function'
      && !(await confirmNotAlreadyInLibrary(form, '/books/', title, year, 'books', status))) return;
    const response = await authenticatedFetch(`${API_BASE}/books/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(book),
    });
    if (response.ok) {
      status.textContent = '';
      form.reset();
      if (titleInput.dataset.coverArtUrl) {
        delete titleInput.dataset.coverArtUrl;
      }
      toggleCollapsible('bookForm');
      loadBooks();
    } else {
      const errorData = await response.json().catch(() => ({}));
      status.textContent = typeof errorData.detail === 'string' ? errorData.detail : 'Could not save this book. Check the fields and try again.';
    }
  } catch (error) {
    status.textContent = error.message === 'Session expired. Please login again.'
      ? 'Your session expired. Sign in again before saving. Your form has not been cleared.'
      : 'Could not confirm the save. Your form has not been cleared. Check your library before retrying to avoid a duplicate.';
  } finally {
    delete form.dataset.saving;
    if (submit) submit.disabled = false;
  }
};

// @lazy-chunk lazy/metadata-manga.js
document.getElementById('searchMangaBtn').onclick = searchMangaMetadata;

document.getElementById('mangaTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchMangaMetadata();
  }
});

document.getElementById('addMangaForm').onsubmit = async function (e) {
  e.preventDefault();
  const form = document.getElementById('addMangaForm');
  if (form.dataset.saving === 'true') return;
  let status = document.getElementById('mangaSaveStatus');
  if (!status) {
    status = document.createElement('p');
    status.id = 'mangaSaveStatus';
    status.setAttribute('role', 'status');
    form.appendChild(status);
  }
  status.textContent = '';
  const titleInput = document.getElementById('mangaTitle');
  const title = titleInput.value.trim();
  if (!title) {
    status.textContent = 'Please enter a manga title.';
    titleInput.focus();
    return;
  }
  const yearVal = document.getElementById('mangaYear').value.trim();
  const year = yearVal ? parseInt(yearVal, 10) : null;
  if (yearVal && (isNaN(year) || year < 0 || year > 9999)) {
    status.textContent = 'Please enter a valid year, or leave it blank.';
    document.getElementById('mangaYear').focus();
    return;
  }

  const manga = {
    title,
    author: document.getElementById('mangaAuthor').value.trim() || null,
    year,
    volumes: mangaWholeNumber(document.getElementById('mangaVolumes').value),
    chapters: mangaWholeNumber(document.getElementById('mangaChapters').value),
    read: document.getElementById('mangaRead').checked,
    review_public: document.getElementById('mangaReviewPublic').checked,
  };
  const genreVal = document.getElementById('mangaGenre').value;
  if (genreVal) manga.genre = genreVal;
  const ratingVal = document.getElementById('mangaRating').value;
  if (ratingVal) manga.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('mangaReview').value;
  if (reviewVal) manga.review = reviewVal;
  if (titleInput.dataset.coverArtUrl) manga.cover_art_url = titleInput.dataset.coverArtUrl;

  form.dataset.saving = 'true';
  const submit = form.querySelector('button[type="submit"]');
  if (submit) submit.disabled = true;
  status.textContent = 'Saving your manga…';
  try {
    if (typeof confirmNotAlreadyInLibrary === 'function'
      && !(await confirmNotAlreadyInLibrary(form, '/manga/', title, year, 'manga', status))) return;
    const response = await authenticatedFetch(`${API_BASE}/manga/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(manga),
    });
    if (response.ok) {
      status.textContent = '';
      form.reset();
      delete titleInput.dataset.coverArtUrl;
      toggleCollapsible('mangaForm');
      loadManga();
    } else {
      const errorData = await response.json().catch(() => ({}));
      status.textContent = typeof errorData.detail === 'string' ? errorData.detail : 'Could not save this manga. Check the fields and try again.';
    }
  } catch (error) {
    status.textContent = error.message === 'Session expired. Please login again.'
      ? 'Your session expired. Sign in again before saving. Your form has not been cleared.'
      : 'Could not confirm the save. Your form has not been cleared. Check your library before retrying to avoid a duplicate.';
  } finally {
    delete form.dataset.saving;
    if (submit) submit.disabled = false;
  }
};

// @lazy-chunk lazy/metadata-podcasts.js
document.getElementById('searchPodcastBtn').onclick = searchPodcastMetadata;

document.getElementById('podcastTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchPodcastMetadata();
  }
});

document.getElementById('addPodcastForm').onsubmit = async function (e) {
  e.preventDefault();
  const form = document.getElementById('addPodcastForm');
  if (form.dataset.saving === 'true') return;
  let status = document.getElementById('podcastSaveStatus');
  if (!status) {
    status = document.createElement('p');
    status.id = 'podcastSaveStatus';
    status.setAttribute('role', 'status');
    form.appendChild(status);
  }
  status.textContent = '';
  const titleInput = document.getElementById('podcastTitle');
  const title = titleInput.value.trim();
  if (!title) {
    status.textContent = 'Please enter a podcast name.';
    titleInput.focus();
    return;
  }
  const yearVal = document.getElementById('podcastYear').value.trim();
  const year = yearVal ? parseInt(yearVal, 10) : null;
  if (yearVal && (isNaN(year) || year < 0 || year > 9999)) {
    status.textContent = 'Please enter a valid year, or leave it blank.';
    document.getElementById('podcastYear').focus();
    return;
  }

  const podcast = {
    title,
    host: document.getElementById('podcastHost').value.trim() || null,
    year,
    episodes: podcastWholeNumber(document.getElementById('podcastEpisodes').value),
    listened: document.getElementById('podcastListened').checked,
    review_public: document.getElementById('podcastReviewPublic').checked,
  };
  const genreVal = document.getElementById('podcastGenre').value;
  if (genreVal) podcast.genre = genreVal;
  const ratingVal = document.getElementById('podcastRating').value;
  if (ratingVal) podcast.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('podcastReview').value;
  if (reviewVal) podcast.review = reviewVal;
  if (titleInput.dataset.coverArtUrl) podcast.cover_art_url = titleInput.dataset.coverArtUrl;

  form.dataset.saving = 'true';
  const submit = form.querySelector('button[type="submit"]');
  if (submit) submit.disabled = true;
  status.textContent = 'Saving your podcast…';
  try {
    if (typeof confirmNotAlreadyInLibrary === 'function'
      && !(await confirmNotAlreadyInLibrary(form, '/podcasts/', title, year, 'podcasts', status))) return;
    const response = await authenticatedFetch(`${API_BASE}/podcasts/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(podcast),
    });
    if (response.ok) {
      status.textContent = '';
      form.reset();
      delete titleInput.dataset.coverArtUrl;
      toggleCollapsible('podcastForm');
      loadPodcasts();
    } else {
      const errorData = await response.json().catch(() => ({}));
      status.textContent = typeof errorData.detail === 'string' ? errorData.detail : 'Could not save this podcast. Check the fields and try again.';
    }
  } catch (error) {
    status.textContent = error.message === 'Session expired. Please login again.'
      ? 'Your session expired. Sign in again before saving. Your form has not been cleared.'
      : 'Could not confirm the save. Your form has not been cleared. Check your library before retrying to avoid a duplicate.';
  } finally {
    delete form.dataset.saving;
    if (submit) submit.disabled = false;
  }
};

// @lazy-chunk lazy/metadata-audiobooks.js
document.getElementById('searchAudiobookBtn').onclick = searchAudiobookMetadata;

document.getElementById('audiobookTitle').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    searchAudiobookMetadata();
  }
});

document.getElementById('addAudiobookForm').onsubmit = async function (e) {
  e.preventDefault();
  const form = document.getElementById('addAudiobookForm');
  if (form.dataset.saving === 'true') return;
  let status = document.getElementById('audiobookSaveStatus');
  if (!status) {
    status = document.createElement('p');
    status.id = 'audiobookSaveStatus';
    status.setAttribute('role', 'status');
    form.appendChild(status);
  }
  status.textContent = '';
  const titleInput = document.getElementById('audiobookTitle');
  const title = titleInput.value.trim();
  if (!title) {
    status.textContent = 'Please enter an audiobook title.';
    titleInput.focus();
    return;
  }
  const yearVal = document.getElementById('audiobookYear').value.trim();
  const year = yearVal ? parseInt(yearVal, 10) : null;
  if (yearVal && (isNaN(year) || year < 0 || year > 9999)) {
    status.textContent = 'Please enter a valid year, or leave it blank.';
    document.getElementById('audiobookYear').focus();
    return;
  }
  const lengthVal = document.getElementById('audiobookLength').value.trim();
  const lengthHours = audiobookHours(lengthVal);
  if (lengthVal && lengthHours === null) {
    status.textContent = 'Please enter the length in hours, like 16.5, or leave it blank.';
    document.getElementById('audiobookLength').focus();
    return;
  }

  const audiobook = {
    title,
    author: document.getElementById('audiobookAuthor').value.trim() || null,
    narrator: document.getElementById('audiobookNarrator').value.trim() || null,
    year,
    length_hours: lengthHours,
    listened: document.getElementById('audiobookListened').checked,
    review_public: document.getElementById('audiobookReviewPublic').checked,
  };
  const genreVal = document.getElementById('audiobookGenre').value;
  if (genreVal) audiobook.genre = genreVal;
  const ratingVal = document.getElementById('audiobookRating').value;
  if (ratingVal) audiobook.rating = parseFloat(ratingVal);
  const reviewVal = document.getElementById('audiobookReview').value;
  if (reviewVal) audiobook.review = reviewVal;
  if (titleInput.dataset.coverArtUrl) audiobook.cover_art_url = titleInput.dataset.coverArtUrl;

  form.dataset.saving = 'true';
  const submit = form.querySelector('button[type="submit"]');
  if (submit) submit.disabled = true;
  status.textContent = 'Saving your audiobook…';
  try {
    if (typeof confirmNotAlreadyInLibrary === 'function'
      && !(await confirmNotAlreadyInLibrary(form, '/audiobooks/', title, year, 'audiobooks', status))) return;
    const response = await authenticatedFetch(`${API_BASE}/audiobooks/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(audiobook),
    });
    if (response.ok) {
      status.textContent = '';
      form.reset();
      delete titleInput.dataset.coverArtUrl;
      toggleCollapsible('audiobookForm');
      loadAudiobooks();
    } else {
      const errorData = await response.json().catch(() => ({ detail: 'Failed to add audiobook' }));
      status.textContent = typeof errorData.detail === 'string' ? errorData.detail : 'Could not save this audiobook. Check the fields and try again.';
    }
  } catch (error) {
    status.textContent = error.message === 'Session expired. Please login again.'
      ? 'Your session expired. Sign in again before saving. Your form has not been cleared.'
      : 'Could not confirm the save. Your form has not been cleared. Check your library before retrying to avoid a duplicate.';
  } finally {
    delete form.dataset.saving;
    if (submit) submit.disabled = false;
  }
};

// @lazy-chunk lazy/export-import.js
function enhanceLibraryCards(tableId) {
  const table = document.getElementById(tableId);
  if (!table) return;
  table.classList.add('mobile-library');
  table.setAttribute('role', 'table');
  const labels = Array.from(table.tHead.rows[0].cells, cell => cell.textContent.trim());
  table.querySelectorAll('thead tr, tbody tr').forEach(row => row.setAttribute('role', 'row'));
  table.querySelectorAll('th').forEach(cell => {
    cell.scope = 'col';
    cell.setAttribute('role', 'columnheader');
    cell.dataset.label = cell.textContent.trim();
  });
  Array.from(table.tBodies[0].rows).forEach((row, rowIndex) => {
    Array.from(row.cells).forEach((cell, index) => {
      const label = labels[index];
      cell.dataset.label = label === 'Public' ? 'Public review' : label;
      cell.setAttribute('role', 'cell');
      cell.classList.add('library-cell');
      const type = index === 0 ? 'cover' : index === 1 ? 'title'
        : label === 'Rating' ? 'rating' : ['Watched', 'Played', 'Listened', 'Read'].includes(label) ? 'status'
        : label === 'Actions' ? 'actions' : 'detail';
      cell.dataset.cardField = type;
      // A coverless title shows its first letter instead of "No cover".
      const name = type === 'cover' ? row.cells[1]?.textContent.trim() : '';
      if (name) { // Edit mode swaps the title for an input; keep the letter it had.
        cell.dataset.initial = (name.match(/[\p{L}\p{N}]/u) || [''])[0].toUpperCase();
        let hash = 0;
        for (const char of name) hash = (hash * 31 + char.codePointAt(0)) % 997;
        cell.style.setProperty('--cover-shift', String((hash % 61) - 30));
        drawLibraryCover(cell, row.cells[1]?.firstChild?.textContent.trim() || name);
      }
      cell.querySelectorAll('input, textarea, select').forEach(input => {
        if (!input.hasAttribute('aria-label')) input.setAttribute('aria-label', cell.dataset.label);
      });
      if (type === 'status' || label === 'Public') {
        const icon = cell.querySelector('.watched-icon');
        if (icon) {
          const complete = icon.classList.contains('watched');
          icon.setAttribute('aria-label', label === 'Public' ? (complete ? 'Public review' : 'Private review')
            : (complete ? label : `Not ${label.toLowerCase()}`));
        }
      }
    });
    const actions = row.cells[row.cells.length - 1];
    if (!actions.querySelector('.library-card-details')) {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'library-card-details';
      button.textContent = 'More details'; button.setAttribute('aria-expanded', 'false');
      const details = Array.from(row.cells).filter(cell => cell.dataset.cardField === 'detail');
      details.forEach((cell, index) => { cell.id = `${tableId}-card-${rowIndex}-detail-${index}`; });
      button.setAttribute('aria-controls', details.map(cell => cell.id).join(' '));
      button.addEventListener('click', () => {
        const expanded = row.classList.toggle('card-expanded');
        button.setAttribute('aria-expanded', String(expanded));
        button.textContent = expanded ? 'Less detail' : 'More details';
      });
      actions.appendChild(button);
    }
    window.OmniFriendRecs?.decorate(actions, row);
    window.OmniLibraryTags?.decorate(row, tableId);
    window.OmniTitleOrigins?.decorate(row, tableId);
    window.OmniLibraryQuick?.decorate(row, tableId);
    syncNextUpButtons(actions);
    groupRowActions(actions);
  });
}

// A title without art gets a drawn cover in Shelf (library-view.css): its name set in
// the format's colour, with the hue and type size Discover and the title pages use
// for the same title (app/explore_art.py hue and word_width). Attributes and custom
// properties only: the cell stays empty, so a poster that loads later replaces it.
const DRAWN_COVER_NARROW = new Set("ijlrtfI.,'!:;|");
const DRAWN_COVER_WIDE = new Set('MWmw');
function drawLibraryCover(cell, title) {
  const name = String(title || '').trim();
  if (!cell || !name) return;
  let hue = 0;
  Array.from(name.toLowerCase()).forEach((char, index) => { hue = (hue + char.codePointAt(0) * (index + 1)) % 360; });
  // Letter widths in twentieths, so the sum is exact and rounds like Python's.
  const letter = char => (DRAWN_COVER_NARROW.has(char) ? 11 : DRAWN_COVER_WIDE.has(char) ? 29
    : char !== char.toLowerCase() ? 26 : 20);
  const longest = Math.max(1, ...name.split(/\s+/).map(word => Number((Array.from(word).reduce((sum, char) => sum + letter(char), 0) / 20).toFixed(1))));
  const length = Array.from(name).length;
  // Long words get smaller type so they fit on one line; long titles shrink so they fit the cover.
  const size = Math.min(12.5, 118 / longest, length > 30 ? 12.5 * Math.sqrt(30 / length) : 12.5);
  cell.dataset.coverTitle = name.length > 120 ? `${name.slice(0, 117)}…` : name;
  cell.style.setProperty('--x-hue', String(hue));
  cell.style.setProperty('--cover-fs', `${size.toFixed(2)}cqi`);
}

// Keep Edit visible and tuck the other row actions into a small "More" menu.
// Buttons keep their classes and data attributes, so every existing handler still works.
function groupRowActions(cell) {
  if (!cell || cell.querySelector('.row-actions')) return;
  const buttons = Array.from(cell.children).filter(node => node.matches && node.matches('button.action-btn'));
  const primary = buttons.find(button => /\bedit-[\w-]+-btn\b/.test(button.className));
  if (!primary) return; // Edit mode (Save/Cancel) keeps its own layout.
  const secondary = buttons.filter(button => button !== primary);
  const wrapper = document.createElement('div');
  wrapper.className = 'row-actions';
  cell.insertBefore(wrapper, primary);
  wrapper.appendChild(primary);
  if (!secondary.length) return;
  const menu = document.createElement('details');
  menu.className = 'row-menu';
  const summary = document.createElement('summary');
  summary.textContent = 'More';
  summary.setAttribute('aria-label', 'More actions');
  const panel = document.createElement('div');
  panel.className = 'row-menu__panel';
  secondary.forEach(button => panel.appendChild(button));
  menu.append(summary, panel);
  wrapper.appendChild(menu);
  // Tables scroll sideways, which would clip a normal dropdown: pin the open menu to the viewport.
  const place = () => {
    const box = summary.getBoundingClientRect();
    const width = Math.max(168, panel.offsetWidth || 168);
    const left = Math.min(window.innerWidth - width - 8, Math.max(8, box.right - width));
    const below = box.bottom + 6;
    const height = panel.offsetHeight || 180;
    // On phones the bottom dock covers the last 70 px of the screen: open upwards before reaching it.
    const dock = document.getElementById('appDock')?.getBoundingClientRect();
    const floor = dock && dock.height && dock.top < window.innerHeight ? dock.top : window.innerHeight;
    const top = below + height > floor - 8 ? Math.max(8, box.top - height - 6) : below;
    panel.style.left = `${left}px`;
    panel.style.top = `${top}px`;
  };
  menu.rowMenuPlace = place;
  menu.addEventListener('toggle', () => {
    if (menu.open) place();
    // On phones the open menu is a sheet at the bottom; app-theme.css moves notices to the top meanwhile.
    document.body?.classList.toggle('row-sheet-open', menu.open || !!document.querySelector?.('details.row-menu[open]'));
  });
}
['scroll', 'resize'].forEach(type => window.addEventListener(type, () => {
  document.querySelectorAll('details.row-menu[open]').forEach(menu => menu.rowMenuPlace?.());
}, { passive: true, capture: true }));

document.addEventListener('click', event => {
  document.querySelectorAll('details.row-menu[open]').forEach(menu => {
    const chosen = event.target.closest && event.target.closest('.row-menu__panel button');
    if (!menu.contains(event.target) || (chosen && menu.contains(chosen))) menu.removeAttribute('open');
  });
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  const open = document.querySelector('details.row-menu[open]');
  if (!open) return;
  open.removeAttribute('open');
  open.querySelector('summary')?.focus();
  event.stopPropagation();
}, true);

// Import Studio is loaded from /static/import-studio.js.

// Statistics functions
function loadStatistics() {
  document.getElementById('statsLoading').style.display = 'none';
  document.getElementById('statsContent').style.display = 'block';
  // Library edits since the last visit should show here: drop cached numbers so the
  // overview and the open format are both read again.
  Object.keys(categoryStatsCache).forEach(key => { delete categoryStatsCache[key]; });
  renderStatsPage();
  loadTimeSpent();
  loadMonthlyReplay();
  loadTasteprint(false);
}

const categoryStatsCache = {};


/* List or Shelf: how the built-in libraries are laid out. The choice is a body
   class and this browser's preference (Shelf until the member picks); rows, edit
   mode and every row handler stay exactly as library.js renders them. On phones
   List is the card layout and Shelf is two or three covers a row. */
(function () {
  const KEY = 'omnitrackr_library_view';
  const VIEWS = ['list', 'shelf'];

  function saved() {
    try {
      const value = localStorage.getItem(KEY);
      // Members who never picked a layout get the covers; anyone who chose List keeps it.
      return VIEWS.includes(value) ? value : 'shelf';
    } catch (_) {
      return 'shelf';
    }
  }

  function apply(view) {
    document.body.classList.toggle('library-view-shelf', view === 'shelf');
    document.querySelectorAll('.library-view-toggle button').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.view === view));
    });
  }

  function choose(view) {
    try { localStorage.setItem(KEY, view); } catch (_) { /* this tab still switches */ }
    apply(view);
  }

  function toggle() {
    const group = document.createElement('div');
    group.className = 'library-view-toggle';
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', 'Library layout');
    [['list', 'List'], ['shelf', 'Shelf']].forEach(([view, label]) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.view = view;
      button.textContent = label;
      button.addEventListener('click', () => choose(view));
      group.appendChild(button);
    });
    return group;
  }

  function init() {
    document.querySelectorAll('.library-panel > .library-heading').forEach(heading => {
      if (heading.querySelector('.library-view-toggle')) return;
      const count = heading.querySelector('.library-count');
      const tools = document.createElement('div');
      tools.className = 'library-heading__tools';
      heading.appendChild(tools);
      if (count) tools.appendChild(count);
      tools.appendChild(toggle());
    });
    apply(saved());
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
