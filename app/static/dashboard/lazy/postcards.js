// ============================================================================
// Recommendation Postcards
// ============================================================================

let recommendationFriends = [];

function postcardElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

async function recommendationError(response, fallback) {
  try {
    const payload = await response.json();
    return payload.detail || fallback;
  } catch (error) {
    return fallback;
  }
}

async function loadRecommendationFriends() {
  try {
    const response = await authenticatedFetch(`${API_BASE}/friends`);
    recommendationFriends = response.ok ? await response.json() : [];
  } catch (error) {
    recommendationFriends = [];
  }
}

function renderRecommendationRequests(postcards) {
  const container = document.getElementById('recommendationRequests');
  if (!container) return;
  container.replaceChildren();
  if (!postcards.length) {
    const empty = postcardElement('div', 'postcards-empty');
    empty.append(postcardElement('strong', '', 'No postcards sent yet.'), postcardElement('span', '', 'Ask a question above. Specific ones get better answers, like "a short game for a rainy Sunday".'));
    container.appendChild(empty);
    return;
  }
  postcards.forEach((postcard) => {
    const card = postcardElement('article', `postcard-request postcard-request--${postcard.state}`);
    const state = postcardElement('span', 'postcard-state', postcard.state);
    const prompt = postcardElement('h4', '', postcard.prompt);
    const meta = postcardElement('p', 'postcard-meta', `${postcard.response_count}/${postcard.max_responses} replies · closes ${new Date(postcard.expires_at).toLocaleDateString()}`);
    const categories = postcardElement('p', 'postcard-categories', postcard.categories.map(item => item.label).join(' · '));
    const actions = postcardElement('div', 'postcard-actions');
    const copy = postcardElement('button', 'action-btn', 'Copy guest link');
    copy.type = 'button'; copy.dataset.action = 'copy-recommendation-link'; copy.dataset.sharePath = postcard.share_path;
    actions.appendChild(copy);
    if (postcard.state === 'open' && recommendationFriends.length) {
      const select = document.createElement('select');
      select.id = `recommendationFriend-${postcard.id}`;
      select.setAttribute('aria-label', 'Choose a friend');
      const placeholder = document.createElement('option');
      placeholder.value = ''; placeholder.textContent = 'Choose a friend';
      select.appendChild(placeholder);
      recommendationFriends.forEach((friendship) => {
        const option = document.createElement('option');
        option.value = String(friendship.friend.id);
        option.textContent = friendship.friend.username;
        select.appendChild(option);
      });
      const invite = postcardElement('button', 'action-btn secondary', 'Invite');
      invite.type = 'button'; invite.dataset.action = 'invite-recommendation-friend'; invite.dataset.requestId = String(postcard.id);
      actions.append(select, invite);
    }
    if (postcard.state === 'open') {
      const close = postcardElement('button', 'action-btn secondary', 'Close');
      close.type = 'button'; close.dataset.action = 'close-recommendation-request'; close.dataset.requestId = String(postcard.id);
      actions.appendChild(close);
    }
    card.append(state, prompt, meta, categories, actions);
    container.appendChild(card);
  });
}

function renderRecommendationInbox(entries) {
  const container = document.getElementById('recommendationInbox');
  if (!container) return;
  container.replaceChildren();
  if (!entries.length) {
    const empty = postcardElement('div', 'postcards-empty');
    empty.append(postcardElement('strong', '', 'Your inbox is quiet.'), postcardElement('span', '', 'Replies will arrive here as private cards for you to review.'));
    container.appendChild(empty);
    return;
  }
  entries.forEach((entry) => {
    const card = postcardElement('article', `postcard-reply postcard-reply--${entry.status}`);
    if (entry.category) card.dataset.format = entry.category;
    const header = postcardElement('div', 'postcard-reply__header');
    header.append(postcardElement('span', 'postcard-reply__category', entry.category_label), postcardElement('span', 'postcard-state', entry.status));
    const title = postcardElement('h4', '', entry.title);
    const via = entry.standing ? ' · through your link' : '';
    const from = postcardElement('p', 'postcard-meta', `From ${entry.guest_name} · ${new Date(entry.created_at).toLocaleDateString()}${via}`);
    const body = postcardElement('div', 'postcard-reply__body');
    if (typeof entry.image === 'string' && /^https:\/\//.test(entry.image)) {
      const img = document.createElement('img');
      img.className = 'postcard-reply__cover'; img.src = entry.image; img.alt = ''; img.loading = 'lazy';
      img.decoding = 'async'; img.referrerPolicy = 'no-referrer'; img.width = 64; img.height = 92;
      body.appendChild(img);
    }
    const text = postcardElement('div', 'postcard-reply__text');
    text.appendChild(title);
    const facts = [entry.year, entry.creator].filter(Boolean).join(' · ');
    if (facts) text.appendChild(postcardElement('p', 'postcard-reply__creator', facts));
    text.appendChild(from);
    body.appendChild(text);
    card.append(header, body);
    if (entry.reason) card.appendChild(postcardElement('blockquote', '', entry.reason));
    if (entry.status !== 'accepted') {
      const actions = postcardElement('div', 'postcard-actions');
      [['save', 'Save for later'], ['library', 'Add to library'], ['next-up', 'Add to Next Up'], ['dismiss', 'Dismiss']].forEach(([action, label]) => {
        // One filled button per reply: adding it to the library is the main answer.
        const button = postcardElement('button', action === 'library' ? 'action-btn' : 'action-btn secondary', label);
        button.type = 'button'; button.dataset.action = 'triage-recommendation'; button.dataset.submissionId = String(entry.id); button.dataset.triageAction = action;
        actions.appendChild(button);
      });
      card.appendChild(actions);
    } else {
      card.appendChild(postcardElement('p', 'postcard-accepted-note', 'Accepted into your library. The original recommendation remains here as context.'));
    }
    container.appendChild(card);
  });
}

function renderRecommendationInvitations(invitations) {
  const container = document.getElementById('recommendationInvitations');
  if (!container) return;
  container.replaceChildren();
  const openInvitations = invitations.filter(invitation => !invitation.responded);
  if (!openInvitations.length) {
    const empty = postcardElement('div', 'postcards-empty');
    empty.append(postcardElement('strong', '', 'No postcards need a reply.'), postcardElement('span', '', 'When a friend asks for a pick, their question will appear here.'));
    container.appendChild(empty);
    return;
  }
  openInvitations.forEach((invitation) => {
    const card = postcardElement('article', 'postcard-invitation');
    card.append(postcardElement('p', 'postcard-meta', `From ${invitation.sender_username} · closes ${new Date(invitation.expires_at).toLocaleDateString()}`), postcardElement('h4', '', invitation.prompt));
    const form = postcardElement('form', 'postcard-invitation__form');
    form.dataset.submitAction = 'respond-recommendation'; form.dataset.requestId = String(invitation.request_id);
    const categoryLabel = postcardElement('label', '', 'Media type');
    const select = document.createElement('select'); select.name = 'category'; select.required = true;
    invitation.categories.forEach((category) => { const option = document.createElement('option'); option.value = category.value; option.textContent = category.label; select.appendChild(option); });
    categoryLabel.appendChild(select);
    const titleLabel = postcardElement('label', '', 'Title');
    const title = document.createElement('input'); title.name = 'title'; title.maxLength = 200; title.required = true; title.placeholder = 'Your pick'; titleLabel.appendChild(title);
    const reasonLabel = postcardElement('label', '', 'Why it fits');
    const reason = document.createElement('textarea'); reason.name = 'reason'; reason.maxLength = 500; reason.rows = 3; reason.placeholder = 'Optional, but a specific reason helps.'; reasonLabel.appendChild(reason);
    const submit = postcardElement('button', 'action-btn', 'Send recommendation'); submit.type = 'submit';
    const formStatus = postcardElement('span', 'postcard-form-status'); formStatus.setAttribute('role', 'status');
    form.append(categoryLabel, titleLabel, reasonLabel, submit, formStatus);
    card.appendChild(form);
    container.appendChild(card);
  });
}

async function loadRecommendationPostcards() {
  const requestsContainer = document.getElementById('recommendationRequests');
  if (!requestsContainer || !hasStoredAuth()) return;
  try {
    await loadRecommendationFriends();
    const [requestsResponse, inboxResponse, invitationsResponse] = await Promise.all([
      authenticatedFetch(`${API_BASE}/recommendations/requests/`),
      authenticatedFetch(`${API_BASE}/recommendations/inbox/`),
      authenticatedFetch(`${API_BASE}/recommendations/invitations/`),
      loadRecommendMeLink(),
    ]);
    if (!requestsResponse.ok || !inboxResponse.ok || !invitationsResponse.ok) throw new Error('Unable to load postcards');
    const [postcards, inbox, invitations] = await Promise.all([requestsResponse.json(), inboxResponse.json(), invitationsResponse.json()]);
    renderRecommendationRequests(postcards);
    renderRecommendationInbox(inbox);
    renderRecommendationInvitations(invitations);
  } catch (error) {
    requestsContainer.textContent = 'Could not load your postcards. Please try again.';
  }
}

async function createRecommendationRequest(event) {
  event.preventDefault();
  const form = event.target;
  const status = document.getElementById('recommendationCreateStatus');
  const categories = Array.from(form.querySelectorAll('input[name="recommendationCategory"]:checked')).map(input => input.value);
  if (!categories.length) { status.textContent = 'Choose at least one media type.'; return; }
  const button = form.querySelector('button[type="submit"]'); button.disabled = true; status.textContent = 'Creating…';
  try {
    const response = await authenticatedFetch(`${API_BASE}/recommendations/requests/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
        prompt: document.getElementById('recommendationPrompt').value,
        categories,
        expires_in_days: Number(document.getElementById('recommendationExpiry').value),
        max_responses: Number(document.getElementById('recommendationMaxResponses').value),
      }),
    });
    if (!response.ok) throw new Error(await recommendationError(response, 'Could not create the postcard.'));
    form.reset();
    form.querySelectorAll('input[name="recommendationCategory"]').forEach(input => { input.checked = true; });
    document.getElementById('recommendationExpiry').value = '7'; document.getElementById('recommendationMaxResponses').value = '10';
    status.textContent = 'Postcard ready.';
    await loadRecommendationPostcards();
  } catch (error) { status.textContent = error.message; } finally { button.disabled = false; }
}

async function copyRecommendationLink(sharePath, standing) {
  const link = new URL(sharePath, location.origin).href;
  try {
    await navigator.clipboard.writeText(link);
    showNotice(standing === 'true' ? 'Link copied. Send it to anyone you want a pick from.' : 'Guest link copied. It opens this one postcard only.', 'success');
  } catch (error) { window.prompt('Copy this link:', link); }
  if (standing === 'true') reportRecommendMe('recommend_link_shared');
}

// ---------------------------------------------------------------- Recommend me something (Dec 2026)

let recommendMeState = null;

function reportRecommendMe(event) {
  try {
    if (typeof navigator.sendBeacon === 'function' && typeof Blob === 'function') {
      navigator.sendBeacon('/api/funnel', new Blob([JSON.stringify({ event })], { type: 'application/json' }));
    }
  } catch (error) { /* analytics only */ }
}

async function loadRecommendMeLink() {
  const box = document.getElementById('recommendMeBody');
  if (!box) return;
  try {
    const response = await authenticatedFetch(`${API_BASE}/recommendations/standing`);
    if (!response.ok) throw new Error('Unable to load your link');
    recommendMeState = await response.json();
    renderRecommendMeLink();
  } catch (error) {
    box.textContent = 'Could not load your link. Please try again.';
  }
}

function renderRecommendMeLink() {
  const box = document.getElementById('recommendMeBody');
  if (!box || !recommendMeState) return;
  box.replaceChildren();
  const link = recommendMeState.link;
  if (!link) {
    const start = postcardElement('div', 'recme-start');
    start.append(postcardElement('p', '', 'Make your link, send it round, and see what people pick for you. You can pause it or swap it for a new one any time.'));
    const make = postcardElement('button', 'action-btn', 'Make my link');
    make.type = 'button'; make.dataset.action = 'recommend-me-save'; make.dataset.recmeMake = 'true';
    start.appendChild(make);
    box.appendChild(start);
    return;
  }
  const url = new URL(link.share_path, location.origin).href;
  const row = postcardElement('div', 'recme-url');
  const field = document.createElement('input');
  field.type = 'text'; field.readOnly = true; field.value = url; field.id = 'recommendMeUrl';
  field.setAttribute('aria-label', 'Your recommend-me link');
  const copy = postcardElement('button', 'action-btn', 'Copy link');
  copy.type = 'button'; copy.dataset.action = 'copy-recommendation-link'; copy.dataset.sharePath = link.share_path; copy.dataset.standing = 'true';
  row.append(field, copy);
  if (typeof navigator.share === 'function') {
    const share = postcardElement('button', 'action-btn secondary', 'Share');
    share.type = 'button'; share.dataset.action = 'recommend-me-share';
    row.appendChild(share);
  }
  const open = postcardElement('a', 'recme-open', 'See what they see');
  open.href = link.share_path; open.target = '_blank'; open.rel = 'noopener';
  row.appendChild(open);
  box.appendChild(row);

  const state = postcardElement('p', 'recme-state');
  const waiting = link.response_count;
  const words = {
    open: waiting ? `${waiting} ${waiting === 1 ? 'pick is' : 'picks are'} waiting for you below.` : 'Open. Nothing waiting yet.',
    full: `Paused for now: ${waiting} picks are waiting. Answer a few and it opens again.`,
    closed: 'Paused. People who open it see that it is resting.',
  };
  state.textContent = words[link.state] || words.open;
  box.appendChild(state);

  const form = postcardElement('form', 'recme-settings');
  form.dataset.submitAction = 'recommend-me-save';
  const promptLabel = postcardElement('label', '', 'The question people see');
  const prompt = document.createElement('textarea');
  prompt.name = 'prompt'; prompt.rows = 2; prompt.minLength = 10; prompt.maxLength = 280; prompt.required = true; prompt.value = link.prompt;
  promptLabel.appendChild(prompt);
  const profile = postcardElement('label', 'recme-check');
  const profileBox = document.createElement('input');
  profileBox.type = 'checkbox'; profileBox.name = 'on_profile'; profileBox.checked = Boolean(link.on_profile);
  profile.append(profileBox, document.createTextNode('Show a "Recommend me something" button on my public profile'));
  const actions = postcardElement('div', 'recme-row');
  const save = postcardElement('button', 'action-btn', 'Save');
  save.type = 'submit';
  const pause = postcardElement('button', 'action-btn secondary', link.state === 'closed' ? 'Open it again' : 'Pause');
  pause.type = 'button'; pause.dataset.action = 'recommend-me-toggle';
  const renew = postcardElement('button', 'action-btn secondary', 'New link');
  renew.type = 'button'; renew.dataset.action = 'recommend-me-renew';
  const status = postcardElement('span', 'postcard-form-status'); status.setAttribute('role', 'status'); status.id = 'recommendMeStatus';
  actions.append(save, pause, renew, status);
  form.append(promptLabel, profile, actions);
  box.appendChild(form);
}

async function saveRecommendMe(changes, message) {
  const status = document.getElementById('recommendMeStatus');
  const response = await authenticatedFetch(`${API_BASE}/recommendations/standing`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(changes),
  });
  if (!response.ok) {
    const text = await recommendationError(response, 'Could not save your link.');
    if (status) status.textContent = text; else showNotice(text);
    return false;
  }
  recommendMeState = await response.json();
  renderRecommendMeLink();
  const after = document.getElementById('recommendMeStatus');
  if (after && message) after.textContent = message;
  return true;
}

async function submitRecommendMe(event) {
  if (event && event.preventDefault) event.preventDefault();
  const form = event && event.target && event.target.closest ? event.target.closest('form') : null;
  if (!form) {
    // "Make my link": the first save makes it with the default question and all nine formats.
    await saveRecommendMe({}, '');
    return;
  }
  await saveRecommendMe({ prompt: form.elements.prompt.value, on_profile: form.elements.on_profile.checked }, 'Saved.');
}

async function toggleRecommendMe() {
  const link = recommendMeState && recommendMeState.link;
  if (!link) return;
  await saveRecommendMe({ open: link.state === 'closed' }, link.state === 'closed' ? 'Open again.' : 'Paused.');
}

async function renewRecommendMe() {
  if (!confirm('Make a new link? The old one stops working. Picks you already have stay in your inbox.')) return;
  const response = await authenticatedFetch(`${API_BASE}/recommendations/standing/new-link`, { method: 'POST' });
  if (!response.ok) { showNotice(await recommendationError(response, 'Could not make a new link.')); return; }
  recommendMeState = await response.json();
  renderRecommendMeLink();
  const status = document.getElementById('recommendMeStatus');
  if (status) status.textContent = 'New link ready. The old one no longer works.';
}

function shareRecommendMe() {
  const link = recommendMeState && recommendMeState.link;
  if (!link || typeof navigator.share !== 'function') return;
  navigator.share({ title: 'Recommend me something', text: link.prompt, url: new URL(link.share_path, location.origin).href })
    .then(() => reportRecommendMe('recommend_link_shared')).catch(() => {});
}

async function closeRecommendationRequest(requestId) {
  if (!confirm('Close this postcard? Existing replies stay in your inbox, but the link will stop accepting new ones.')) return;
  const response = await authenticatedFetch(`${API_BASE}/recommendations/requests/${requestId}/close`, { method: 'POST' });
  if (!response.ok) { showNotice(await recommendationError(response, 'Could not close the postcard.')); return; }
  loadRecommendationPostcards();
}

async function inviteRecommendationFriend(requestId) {
  const select = document.getElementById(`recommendationFriend-${requestId}`);
  const friendId = Number(select?.value);
  if (!friendId) { showNotice('Choose a friend first.'); return; }
  const response = await authenticatedFetch(`${API_BASE}/recommendations/requests/${requestId}/invite`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ friend_id: friendId }),
  });
  if (!response.ok) { showNotice(await recommendationError(response, 'Could not send the invitation.')); return; }
  showNotice('Postcard invitation sent.', 'success');
  loadRecommendationPostcards();
}

async function triageRecommendation(submissionId, action) {
  const response = await authenticatedFetch(`${API_BASE}/recommendations/submissions/${submissionId}/triage`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action }),
  });
  if (!response.ok) { showNotice(await recommendationError(response, 'Could not update that recommendation.')); return; }
  librarySearchIndexReady = false;
  loadRecommendationPostcards();
}

async function respondToRecommendation(event) {
  event.preventDefault();
  const form = event.target; const button = form.querySelector('button[type="submit"]'); const status = form.querySelector('[role="status"]');
  button.disabled = true; status.textContent = 'Sending…';
  const response = await authenticatedFetch(`${API_BASE}/recommendations/requests/${form.dataset.requestId}/respond`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
      category: form.elements.category.value, title: form.elements.title.value, reason: form.elements.reason.value,
    }),
  });
  if (!response.ok) { status.textContent = await recommendationError(response, 'Could not send your recommendation.'); button.disabled = false; return; }
  status.textContent = 'Delivered.';
  loadRecommendationPostcards();
}

