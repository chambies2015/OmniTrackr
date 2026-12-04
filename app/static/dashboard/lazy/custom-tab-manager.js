function showCustomTabManager() {
  document.getElementById('customTabManagerModal').style.display = 'flex';
  loadCustomTabsList();
}

function closeCustomTabManager() {
  document.getElementById('customTabManagerModal').style.display = 'none';
  resetCustomTabFormState();
}

async function loadCustomTabsList() {
  try {
    if (!hasStoredAuth()) return;
    
    const listContainer = document.getElementById('customTabsList');
    if (listContainer) {
      listContainer.innerHTML = '<div class="custom-tab-list-status custom-tab-list-status-muted">Loading your tabs…</div>';
    }
    
    const response = await fetch(`${API_BASE}/custom-tabs/`, authFetchOptions());
    
    if (response.ok) {
      const tabs = await response.json();
      if (listContainer) {
        if (tabs.length === 0) {
          listContainer.innerHTML = '<div class="custom-tab-list-status custom-tab-list-status-muted">No custom tabs yet. Make one for anything the built-in shelves don\'t cover, like board games or concerts.</div>';
        } else {
          const sources = { none: 'Typed in by hand', omdb: 'Details from OMDb', jikan: 'Details from Jikan', rawg: 'Details from RAWG' };
          listContainer.innerHTML = tabs.map(tab => {
            const count = tab.fields?.length || 0;
            const initial = escapeHtml((String(tab.name || '').trim().charAt(0) || '?').toUpperCase());
            return `
              <div class="custom-tab-list-item">
                <span class="custom-tab-list-item__mark" aria-hidden="true">${initial}</span>
                <div class="custom-tab-list-item__text">
                  <strong>${escapeHtml(tab.name)}</strong>
                  <div class="custom-tab-list-meta">
                    ${escapeHtml(sources[tab.source_type] || 'Typed in by hand')} · ${count} ${count === 1 ? 'field' : 'fields'}
                  </div>
                </div>
                <div class="custom-tab-list-item__actions">
                  <button type="button" class="action-btn secondary" data-action="edit-custom-tab" data-tab-id="${tab.id}" aria-label="Edit ${escapeHtml(tab.name)}">Edit</button>
                  <button type="button" class="action-btn btn-danger" data-action="delete-custom-tab" data-tab-id="${tab.id}" aria-label="Delete ${escapeHtml(tab.name)}">Delete</button>
                </div>
              </div>
            `;
          }).join('');
        }
      }
    } else {
      if (listContainer) {
        listContainer.innerHTML = '<div class="custom-tab-list-status custom-tab-list-status-danger">Your custom tabs didn\'t load. Close this window and open it again to retry.</div>';
      }
    }
  } catch (error) {
    console.error('Error loading custom tabs list:', error);
    const listContainer = document.getElementById('customTabsList');
    if (listContainer) {
      listContainer.innerHTML = '<div class="custom-tab-list-status custom-tab-list-status-danger">Your custom tabs didn\'t load. Check your connection, then close this window and open it again.</div>';
    }
  }
}

function showCreateCustomTabForm() {
  document.getElementById('createCustomTabForm').style.display = 'block';
  document.getElementById('customTabFieldsList').innerHTML = '';
  customTabFieldCounter = 0;
  const form = document.getElementById('newCustomTabForm');
  if (form) {
    delete form.dataset.editingTabId;
  }
  const submitBtn = form?.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.textContent = 'Create tab';
}

function cancelCreateCustomTab() {
  document.getElementById('createCustomTabForm').style.display = 'none';
  document.getElementById('newCustomTabForm').reset();
  resetCustomTabFormState();
}

function addCustomTabField(fieldData = null) {
  const container = document.getElementById('customTabFieldsList');
  if (!container) return;
  
  const existingFields = Array.from(container.children).length;
  if (existingFields >= 30) {
    showNotice('A tab can have up to 30 fields.');
    return;
  }
  
  const fieldId = customTabFieldCounter++;
  
  // The key is how values are stored on each item, so a field that already exists keeps its key.
  // New fields get one made from the label; members only ever see the label.
  const fieldDiv = document.createElement('div');
  fieldDiv.className = `custom-tab-field-${fieldId} custom-tab-field-row`;
  fieldDiv.innerHTML = `
    <div class="custom-tab-field-grid">
      <label class="custom-tab-field-cell custom-tab-field-cell--label" for="fieldLabel${fieldId}">
        <span>Field name</span>
        <input type="text" placeholder="Players, Venue, Score…" id="fieldLabel${fieldId}" required maxlength="100" autocomplete="off" class="custom-tab-field-input">
      </label>
      <input type="hidden" id="fieldKey${fieldId}">
      <label class="custom-tab-field-cell" for="fieldType${fieldId}">
        <span>Kind</span>
        <select id="fieldType${fieldId}" required class="custom-tab-field-input">
          <option value="text">Short text</option>
          <option value="number">Number</option>
          <option value="date">Date</option>
          <option value="boolean">Yes or no</option>
          <option value="rating">Score out of 10</option>
          <option value="review">Longer notes</option>
          <option value="status">Done or not</option>
        </select>
      </label>
      <label class="custom-tab-field-label" for="fieldRequired${fieldId}">
        <input type="checkbox" id="fieldRequired${fieldId}">
        Required
      </label>
      <button type="button" class="custom-tab-field-remove" data-action="remove-custom-tab-field" data-field-id="${fieldId}" aria-label="Remove this field">Remove</button>
    </div>
  `;
  
  container.appendChild(fieldDiv);
  
  const keyInput = fieldDiv.querySelector(`#fieldKey${fieldId}`);
  const labelInput = fieldDiv.querySelector(`#fieldLabel${fieldId}`);
  const typeSelect = fieldDiv.querySelector(`#fieldType${fieldId}`);
  const requiredInput = fieldDiv.querySelector(`#fieldRequired${fieldId}`);
  if (fieldData) {
    if (keyInput) keyInput.value = fieldData.key || '';
    if (labelInput) labelInput.value = fieldData.label || '';
    if (typeSelect) typeSelect.value = fieldData.field_type || 'text';
    if (requiredInput) requiredInput.checked = !!fieldData.required;
  }
  if (keyInput && labelInput && !(fieldData && fieldData.key)) {
    labelInput.addEventListener('input', () => {
      keyInput.value = customTabFieldKeyFor(labelInput.value, container, keyInput);
    });
  }
  if (!fieldData) labelInput?.focus();
}

// "Players (min)" -> "players_min"; numbered when another field already uses it.
function customTabFieldKeyFor(label, container, own) {
  let base = String(label || '').toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40);
  if (!base) base = 'field';
  if (/^[0-9]/.test(base)) base = `f_${base}`;
  const taken = new Set(Array.from(container.querySelectorAll('input[id^="fieldKey"]'))
    .filter(input => input !== own).map(input => input.value.trim()));
  let key = base;
  for (let n = 2; taken.has(key); n += 1) key = `${base}_${n}`;
  return key;
}

function validateFieldKey(input, container) {
  const value = input.value.trim();
  if (!value) return;
  
  if (!/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(value)) {
    input.setCustomValidity('Must start with letter/underscore, alphanumeric only');
  } else {
    const fieldDivs = Array.from(container.children);
    const duplicates = fieldDivs.filter(div => {
      const fieldId = div.className.match(/custom-tab-field-(\d+)/)?.[1];
      if (!fieldId) return false;
      const otherKeyInput = div.querySelector(`#fieldKey${fieldId}`);
      return otherKeyInput && otherKeyInput !== input && otherKeyInput.value.trim() === value;
    });
    
    if (duplicates.length > 0) {
      input.setCustomValidity('Field key must be unique');
    } else {
      input.setCustomValidity('');
    }
  }
}

