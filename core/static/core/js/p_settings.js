// ----- CSRF Token Getter (must be global) -----
function getCookie(name) {
  const value = `; ${document.cookie}`;
  const parts = value.split(`; ${name}=`);
  if (parts.length === 2) return parts.pop().split(";").shift();
}

function showNotification(message, type) {
  const notification = document.createElement("div");
  notification.textContent = message;
  const isMobile = window.matchMedia("(orientation: portrait)").matches;
  notification.style.cssText = `
    position: fixed;
    top: ${isMobile ? '5rem' : '4rem'};
    left: 50%;
    transform: translateX(-50%);
    background: #4CAF50;
    color: white;
    padding: ${isMobile ? '20px 40px' : '12px 24px'};
    border-radius: ${isMobile ? '12px' : '6px'};
    z-index: 9999;
    font-weight: 500;
    font-size: ${isMobile ? '2.5rem' : '1rem'};
    width: ${isMobile ? '90%' : 'auto'};
    max-width: ${isMobile ? '90%' : 'auto'};
    text-align: center;
    box-sizing: border-box;
  `;
  document.body.appendChild(notification);
  setTimeout(() => notification.remove(), 2000);
}

// ----- Rating Mode (Scoring System) -----
function saveRatingMode(value) {
  return fetch("/update-rating-mode/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCookie("csrftoken"),
    },
    body: JSON.stringify({ rating_mode: value }),
  })
    .then(res => res.json())
    .then(res => {
      if (res.success) {
        showNotification("Scoring system updated!");
        return true;
      } else {
        alert(res.error || "Failed to update scoring system.");
        return false;
      }
    })
    .catch(err => {
      alert("Request failed.");
      return false;
    });
}

document.addEventListener("DOMContentLoaded", function () {
  const activityDateModes = document.getElementById('activity-date-modes');
  if (activityDateModes) {
    const buttons = [...activityDateModes.querySelectorAll('button[data-mode]')];
    const selectedButton = () => buttons.find(button => button.getAttribute('aria-pressed') === 'true');
    const selectMode = mode => {
      buttons.forEach(button => {
        const selected = button.dataset.mode === mode;
        button.classList.toggle('active', selected);
        button.setAttribute('aria-pressed', String(selected));
      });
    };
    activityDateModes.addEventListener('click', async event => {
      const button = event.target.closest('button[data-mode]');
      if (!button || button.disabled || button.getAttribute('aria-pressed') === 'true') return;
      const previousMode = selectedButton()?.dataset.mode || 'combined';
      buttons.forEach(control => { control.disabled = true; });
      selectMode(button.dataset.mode);
      try {
        const response = await fetch(activityDateModes.dataset.saveUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
          body: JSON.stringify({ mode: button.dataset.mode }),
        });
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error('Unable to save activity date preference.');
        showNotification('Activity date preference updated!');
      } catch (error) {
        selectMode(previousMode);
        alert('Could not save activity date preference. Please try again.');
      } finally {
        buttons.forEach(control => { control.disabled = false; });
      }
    });
  }

  const extraSearchOptions = document.getElementById('extra-search-options');
  if (extraSearchOptions) {
    const buttons = [...extraSearchOptions.querySelectorAll('button[data-type]')];
    extraSearchOptions.addEventListener('click', async event => {
      const button = event.target.closest('button[data-type]');
      if (!button || button.disabled) return;
      const previous = button.getAttribute('aria-pressed') === 'true';
      const setEnabled = (control, enabled) => {
        control.setAttribute('aria-pressed', String(enabled));
        control.classList.toggle('active', enabled);
      };
      buttons.forEach(control => { control.disabled = true; });
      setEnabled(button, !previous);
      try {
        const response = await fetch(extraSearchOptions.dataset.saveUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
          body: JSON.stringify({ type: button.dataset.type, enabled: !previous }),
        });
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error('Unable to save extra search options.');
        buttons.forEach(control => setEnabled(control, data.extra_search_options[control.dataset.type] === true));
        window.dispatchEvent(new CustomEvent('extra-search-options-updated', { detail: data.extra_search_options }));
        showNotification('Search options updated!');
      } catch (error) {
        setEnabled(button, previous);
        alert('Could not save search options. Please try again.');
      } finally {
        buttons.forEach(control => { control.disabled = false; });
      }
    });
  }

  const adultContentToggle = document.getElementById('allow-adult-content');
  adultContentToggle?.addEventListener('change', async () => {
    const enabled = adultContentToggle.checked;
    const stateText = document.getElementById('adult-content-state');
    adultContentToggle.disabled = true;
    stateText.textContent = enabled ? 'Enabled' : 'Disabled';
    try {
      const response = await fetch('/settings/update_adult_content/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
        body: JSON.stringify({ enabled }),
      });
      const data = await response.json();
      if (!response.ok || !data.success) throw new Error('Unable to save adult content preference.');
      try { localStorage.setItem('adult-content-preference-version', Date.now().toString()); } catch (error) { /* Storage is optional. */ }
      showNotification('18+ content preference updated!');
    } catch (error) {
      adultContentToggle.checked = !enabled;
      stateText.textContent = adultContentToggle.checked ? 'Enabled' : 'Disabled';
      alert('Could not save adult content preference. Please try again.');
    } finally {
      adultContentToggle.disabled = false;
    }
  });

  const cardOverlaySettings = document.getElementById('list-card-overlay-settings');
  cardOverlaySettings?.addEventListener('click', async event => {
    const button = event.target.closest('button[data-mode]');
    const group = button?.closest('.card-overlay-type');
    if (!group || button.disabled || button.getAttribute('aria-pressed') === 'true') return;
    const buttons = [...group.querySelectorAll('button[data-mode]')];
    const previousMode = buttons.find(control => control.getAttribute('aria-pressed') === 'true')?.dataset.mode || 'full';
    const selectMode = mode => buttons.forEach(control => control.setAttribute('aria-pressed', String(control.dataset.mode === mode)));
    buttons.forEach(control => { control.disabled = true; });
    selectMode(button.dataset.mode);
    try {
      const response = await fetch('/settings/update_list_card_overlays/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
        body: JSON.stringify({ media_type: group.dataset.type, mode: button.dataset.mode }),
      });
      const data = await response.json();
      if (!response.ok || !data.success) throw new Error('Unable to save card overlay preference.');
      showNotification('List card overlay updated!');
    } catch (error) {
      selectMode(previousMode);
      alert('Could not save card overlay preference. Please try again.');
    } finally {
      buttons.forEach(control => { control.disabled = false; });
    }
  });

  const bannerNotesToggle = document.getElementById('show-banner-notes');
  if (bannerNotesToggle) {
    const stateText = document.getElementById('banner-notes-state');
    bannerNotesToggle.addEventListener('change', async () => {
      const enabled = bannerNotesToggle.checked;
      bannerNotesToggle.disabled = true;
      stateText.textContent = enabled ? 'Enabled' : 'Disabled';
      try {
        const response = await fetch('/settings/update_banner_notes/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
          body: JSON.stringify({ enabled }),
        });
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error('Unable to save banner notes preference.');
        showNotification('Banner notes updated!');
      } catch (error) {
        bannerNotesToggle.checked = !enabled;
        stateText.textContent = bannerNotesToggle.checked ? 'Enabled' : 'Disabled';
        alert('Could not save banner notes preference. Please try again.');
      } finally {
        bannerNotesToggle.disabled = false;
      }
    });
  }

  const favoriteSectionsForm = document.getElementById('favorite-sections-form');
  if (favoriteSectionsForm) {
    let dragged = null;
    let suppressClick = false;
    let pendingSections = null;
    let saving = false;

    // Serialize saves so a slower earlier request cannot overwrite a later change.
    async function saveFavoriteSections() {
      pendingSections = [...favoriteSectionsForm.children].map(button => ({
        id: button.dataset.id,
        visible: button.getAttribute('aria-pressed') === 'true',
      }));
      if (saving) return;
      saving = true;
      let failed = false;
      while (pendingSections) {
        const sections = pendingSections;
        pendingSections = null;
        try {
          const response = await fetch('/settings/update_favorite_sections/', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
            body: JSON.stringify({ sections }),
          });
          const data = await response.json();
          if (!response.ok || !data.success) throw new Error('Unable to save favorite sections');
          failed = false;
        } catch (error) {
          failed = true;
        }
      }
      saving = false;
      if (failed) alert('Could not save favorite sections. Please try again.');
      else showNotification('Favorite sections updated!');
    }

    favoriteSectionsForm.addEventListener('pointerdown', () => { suppressClick = false; });
    favoriteSectionsForm.addEventListener('keydown', event => {
      const button = event.target.closest('.details-section-box[data-id]');
      if (button && (event.key === 'Enter' || event.key === ' ')) {
        event.preventDefault();
        button.click();
      }
    });
    favoriteSectionsForm.addEventListener('click', event => {
      const button = event.target.closest('.details-section-box[data-id]');
      if (!button || (suppressClick && event.detail > 0)) return;
      const visible = button.getAttribute('aria-pressed') !== 'true';
      button.setAttribute('aria-pressed', String(visible));
      button.classList.toggle('active', visible);
      saveFavoriteSections();
    });
    favoriteSectionsForm.addEventListener('dragstart', event => {
      dragged = event.target.closest('.details-section-box[data-id]');
      if (!dragged) return;
      suppressClick = true;
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData('text/plain', dragged.dataset.id);
      // Let the browser capture the drag image before changing hit testing.
      const item = dragged;
      setTimeout(() => {
        if (dragged === item) item.classList.add('dragging');
      }, 0);
    });
    favoriteSectionsForm.addEventListener('dragover', event => {
      if (!dragged) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = 'move';
      const others = [...favoriteSectionsForm.children].filter(button => button !== dragged);
      const next = others.find(button => {
        const rect = button.getBoundingClientRect();
        return event.clientY < rect.top ||
          (event.clientY <= rect.bottom && event.clientX < rect.left + rect.width / 2);
      });
      if (next) {
        if (dragged.nextElementSibling !== next) favoriteSectionsForm.insertBefore(dragged, next);
      } else if (favoriteSectionsForm.lastElementChild !== dragged) {
        favoriteSectionsForm.appendChild(dragged);
      }
    });
    favoriteSectionsForm.addEventListener('drop', event => { if (dragged) event.preventDefault(); });
    favoriteSectionsForm.addEventListener('dragend', () => {
      if (!dragged) return;
      dragged.classList.remove('dragging');
      dragged = null;
      saveFavoriteSections();
    });
  }

  const liveSearchSettings = document.getElementById('live-search-settings');
  if (liveSearchSettings) {
    const buttons = [...liveSearchSettings.querySelectorAll('.live-search-type')];
    let saving = false;
    liveSearchSettings.addEventListener('click', async event => {
      const button = event.target.closest('.live-search-type');
      if (!button || saving) return;
      const previous = button.getAttribute('aria-pressed') === 'true';
      saving = true;
      buttons.forEach(item => { item.disabled = true; });
      button.setAttribute('aria-pressed', String(!previous));
      try {
        const response = await fetch('/settings/update_live_search/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
          body: JSON.stringify({ media_type: button.dataset.type, enabled: !previous }),
        });
        if (!response.ok) throw new Error('Unable to save live search settings');
        const data = await response.json();
        if (!data.success) throw new Error('Unable to save live search settings');
        buttons.forEach(item => item.setAttribute('aria-pressed', String(data.live_search_settings[item.dataset.type] === true)));
        window.dispatchEvent(new CustomEvent('live-search-settings-updated', { detail: data.live_search_settings }));
        showNotification('Live search updated.');
      } catch (error) {
        button.setAttribute('aria-pressed', String(previous));
        alert('Could not save live search settings. Please try again.');
        console.error(error);
      } finally {
        saving = false;
        buttons.forEach(item => { item.disabled = false; });
      }
    });
  }
  // ----- Scoring System Buttons -----
  const ratingButtons = [...document.querySelectorAll('#rating-mode-form .rating-mode-button')];
  let savingRatingMode = false;
  function selectRatingMode(value) {
    ratingButtons.forEach(button => {
      const selected = button.dataset.value === value;
      button.classList.toggle('active', selected);
      button.setAttribute('aria-pressed', String(selected));
    });
  }
  ratingButtons.forEach(button => button.addEventListener('click', async () => {
    if (savingRatingMode || button.getAttribute('aria-pressed') === 'true') return;
    const previous = ratingButtons.find(item => item.getAttribute('aria-pressed') === 'true')?.dataset.value;
    savingRatingMode = true;
    selectRatingMode(button.dataset.value);
    ratingButtons.forEach(item => { item.disabled = true; });
    try {
      if (!await saveRatingMode(button.dataset.value)) selectRatingMode(previous);
    } finally {
      savingRatingMode = false;
      ratingButtons.forEach(item => { item.disabled = false; });
    }
  }));

  // ----- Custom Select for Font Family -----
  function setupFontCustomSelect() {
    const wrapper = document.getElementById('font-select-wrapper');
    if (!wrapper) return;

    const select = wrapper.querySelector('#font-custom-select');
    const trigger = select.querySelector('.custom-select-trigger');
    const options = select.querySelectorAll('.custom-option');
    const originalSelect = document.getElementById('font-family-select');

    // Toggle dropdown
    trigger.addEventListener('click', (e) => {
      e.stopPropagation();
      if (!select.classList.contains('open')) {
        const rect = trigger.getBoundingClientRect();
        const spaceBelow = window.innerHeight - rect.bottom;
        
        if (spaceBelow < 220 && rect.top > spaceBelow) {
          select.classList.add('drop-up');
        } else {
          select.classList.remove('drop-up');
        }
      }
      select.classList.toggle('open');
    });

    // Handle option click
    options.forEach(option => {
      option.addEventListener('click', () => {
        const value = option.dataset.value;
        originalSelect.value = value;

        // Update trigger
        trigger.innerHTML = option.innerHTML;
        const arrow = document.createElement('div');
        arrow.className = 'arrow';
        trigger.appendChild(arrow);

        // Update selected class
        options.forEach(opt => opt.classList.remove('selected'));
        option.classList.add('selected');

        // Close dropdown
        select.classList.remove('open');

        // Save preference and apply immediately
        localStorage.setItem('user-font', value);
        document.documentElement.setAttribute('data-font', value);
        showNotification("Font style updated!");
      });
    });

    // Close when clicking outside
    window.addEventListener('click', e => {
      if (!select.contains(e.target)) {
        select.classList.remove('open');
      }
    });

    // Set initial value from localStorage (handle legacy 'system' key)
    let savedFont = localStorage.getItem('user-font') || 'inter';
    if (savedFont === 'system') savedFont = 'inter';

    originalSelect.value = savedFont;
    const initialOption = select.querySelector(`.custom-option[data-value="${savedFont}"]`);
    if (initialOption) {
      trigger.innerHTML = initialOption.innerHTML;
      const arrow = document.createElement('div');
      arrow.className = 'arrow';
      trigger.appendChild(arrow);
      initialOption.classList.add('selected');
    }
  }
  setupFontCustomSelect();

  // ----- Navigation Buttons Logic -----
  const navForm = document.getElementById("nav-items-form");

  if (navForm) {
    let draggedItem = null;

    // Click to toggle visibility
    navForm.addEventListener('click', (e) => {
      const box = e.target.closest('.nav-item-box');
      if (box && !e.target.closest('.nav-item-checkbox')) {
        const checkbox = box.querySelector('.nav-item-checkbox');
        checkbox.checked = !checkbox.checked;
        box.classList.toggle('active', checkbox.checked);
        saveNavItems();
      }
    });

    // Drag and drop
    navForm.addEventListener('dragstart', (e) => {
      const box = e.target.closest('.nav-item-box');
      if (box) {
        draggedItem = box;
        setTimeout(() => box.classList.add('dragging'), 0);
      }
    });

    navForm.addEventListener('dragend', (e) => {
      const box = e.target.closest('.nav-item-box');
      if (box) {
        box.classList.remove('dragging');
        saveNavItems();
        draggedItem = null;
      }
    });

    navForm.addEventListener('dragenter', (e) => {
      e.preventDefault(); // Required to stop cursor flickering
    });

    navForm.addEventListener('dragover', (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move'; // Force the 'move' cursor
      
      const afterElement = getDragAfterElement(navForm, e.clientX, e.clientY);
      const dragging = navForm.querySelector('.dragging');
      
      if (dragging && afterElement !== undefined) {
        if (afterElement === null) {
          navForm.appendChild(dragging);
        } else if (afterElement !== dragging) {
          navForm.insertBefore(dragging, afterElement);
        }
      }
    });

    function getDragAfterElement(container, x, y) {
      const draggableElements = [...container.querySelectorAll('.nav-item-box:not(.dragging)')];

      // 1. Check if we are directly hovering over a valid target
      for (const child of draggableElements) {
        const box = child.getBoundingClientRect();
        if (x >= box.left && x <= box.right && y >= box.top && y <= box.bottom) {
          const boxCenterX = box.left + box.width / 2;
          return x < boxCenterX ? child : child.nextElementSibling;
        }
      }

      // 2. Fallbacks for overshooting the container (dragging too far left/right/top/bottom)
      if (draggableElements.length > 0) {
        const lastElement = draggableElements[draggableElements.length - 1];
        const lastBox = lastElement.getBoundingClientRect();
        if (y > lastBox.bottom || (y >= lastBox.top && y <= lastBox.bottom && x > lastBox.right)) {
          return null; // Append to end
        }

        const firstElement = draggableElements[0];
        const firstBox = firstElement.getBoundingClientRect();
        if (y < firstBox.top || (y >= firstBox.top && y <= firstBox.bottom && x < firstBox.left)) {
          return firstElement; // Insert at start
        }
      }

      return undefined; // Do nothing if hovering over empty space or the dragged item itself
    }

    function saveNavItems() {
      const boxes = document.querySelectorAll(".nav-item-box");
      const data = Array.from(boxes).map((box, index) => ({
        id: box.dataset.id,
        position: index + 1,
        visible: box.querySelector(".nav-item-checkbox").checked
      }));

      fetch("/update-nav-items/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken"),
        },
        body: JSON.stringify({ items: data }),
      })
        .then(res => res.json())
        .then(res => {
          if (res.success) {
            showNotification("Navigation buttons updated!");
            setTimeout(() => window.location.reload(true), 1000);
          } else {
            alert("Update failed.");
          }
        })
        .catch(err => {
          console.error("Error:", err);
          alert("Error updating items.");
        });
    }
  }

// ----- Details Sections Logic -----
  const detailsForm = document.getElementById("details-sections-form");

  if (detailsForm) {
    // --- AUTO-HEAL: Check if "people" section exists, if not, add it ---
    let hasPeople = false;
    detailsForm.querySelectorAll('.details-section-box').forEach(box => {
      if (box.dataset.id === 'people') hasPeople = true;
    });
    
    if (!hasPeople) {
      const peopleBox = document.createElement('div');
      peopleBox.className = 'details-section-box active';
      peopleBox.dataset.id = 'people';
      peopleBox.draggable = true;
      peopleBox.innerHTML = `
        <input type="checkbox" class="details-checkbox" checked>
        <span class="details-name">People</span>
        <div class="details-pills">
          <span class="details-pill">All</span>
        </div>
      `;
      
      // Try to insert it right after the 'Cast' section
      const castBox = Array.from(detailsForm.children).find(el => el.dataset.id === 'cast');
      if (castBox && castBox.nextSibling) {
          detailsForm.insertBefore(peopleBox, castBox.nextSibling);
      } else {
          detailsForm.appendChild(peopleBox);
      }
      
      // Silently save the new layout to the backend!
      setTimeout(saveDetailsSections, 500); 
    }
    // -------------------------------------------------------------------

    let draggedDetailsItem = null;

    detailsForm.addEventListener('click', (e) => {
      const box = e.target.closest('.details-section-box');
      if (box) {
        const checkbox = box.querySelector('.details-checkbox');
        checkbox.checked = !checkbox.checked;
        box.classList.toggle('active', checkbox.checked);
        saveDetailsSections();
      }
    });

    detailsForm.addEventListener('dragstart', (e) => {
      const box = e.target.closest('.details-section-box');
      if (box) {
        draggedDetailsItem = box;
        setTimeout(() => box.classList.add('dragging'), 0);
      }
    });

    detailsForm.addEventListener('dragend', (e) => {
      const box = e.target.closest('.details-section-box');
      if (box) {
        box.classList.remove('dragging');
        saveDetailsSections();
        draggedDetailsItem = null;
      }
    });

    detailsForm.addEventListener('dragenter', (e) => {
      e.preventDefault(); // Required to stop cursor flickering
    });

    detailsForm.addEventListener('dragover', (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move'; // Force the 'move' cursor

      const afterElement = getDragAfterDetailsElement(detailsForm, e.clientX, e.clientY);
      const dragging = detailsForm.querySelector('.dragging');
      
      if (dragging && afterElement !== undefined) {
        if (afterElement === null) {
          detailsForm.appendChild(dragging);
        } else if (afterElement !== dragging) {
          detailsForm.insertBefore(dragging, afterElement);
        }
      }
    });

    function getDragAfterDetailsElement(container, x, y) {
      const draggableElements = [...container.querySelectorAll('.details-section-box:not(.dragging)')];

      // 1. Check if we are directly hovering over a valid target
      for (const child of draggableElements) {
        const box = child.getBoundingClientRect();
        if (x >= box.left && x <= box.right && y >= box.top && y <= box.bottom) {
          const boxCenterX = box.left + box.width / 2;
          return x < boxCenterX ? child : child.nextElementSibling;
        }
      }

      // 2. Fallbacks for overshooting the container
      if (draggableElements.length > 0) {
        const lastElement = draggableElements[draggableElements.length - 1];
        const lastBox = lastElement.getBoundingClientRect();
        if (y > lastBox.bottom || (y >= lastBox.top && y <= lastBox.bottom && x > lastBox.right)) {
          return null; // Append to end
        }

        const firstElement = draggableElements[0];
        const firstBox = firstElement.getBoundingClientRect();
        if (y < firstBox.top || (y >= firstBox.top && y <= firstBox.bottom && x < firstBox.left)) {
          return firstElement; // Insert at start
        }
      }

      return undefined; // Do nothing if hovering over empty space or the dragged item itself
    }

    function saveDetailsSections() {
      const boxes = detailsForm.querySelectorAll(".details-section-box");
      const data = Array.from(boxes).map(box => ({
        id: box.dataset.id,
        name: box.querySelector(".details-name").textContent,
        visible: box.querySelector(".details-checkbox").checked
      }));

      fetch("/update-details-sections/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken"),
        },
        body: JSON.stringify({ sections: data }),
      })
        .then(res => res.json())
        .then(res => {
          if (res.success) {
            showNotification("Details sections updated!");
          } else {
            alert("Update failed.");
          }
        })
        .catch(err => {
          console.error("Error:", err);
          alert("Error updating sections.");
        });
    }
  }

  // ----- API Key Management -----
  document.querySelectorAll(".save-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const row = btn.closest("tr");
      const id = row.dataset.id;
      const keyName = row.querySelector(".key-name").value;
      const key1 = row.querySelector(".key-1").value;
      const key2 = row.querySelector(".key-2").value;

      const response = await fetch("/api/update_key/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken"),
        },
        body: JSON.stringify({ id, name: keyName, key_1: key1, key_2: key2 }),
      });

      const data = await response.json();
      alert(data.message || data.error);
    });
  });

  document.querySelectorAll(".delete-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const row = btn.closest("tr");
      const id = row.dataset.id;

      const response = await fetch("/api/delete_key/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken"),
        },
        body: JSON.stringify({ id }),
      });

      const data = await response.json();
      alert(data.message || data.error);
      if (response.ok) {
        row.remove();
        // Show add row if it was hidden
        const addRow = document.getElementById('add-key-row');
        if (addRow) addRow.style.display = '';
      }
    });
  });

  const addKeyBtn = document.getElementById("add-key-btn");
  if (addKeyBtn) {
    addKeyBtn.addEventListener("click", async () => {
      const name = document.getElementById("new-name").value;
      const key1 = document.getElementById("new-key-1").value;
      const key2 = document.getElementById("new-key-2").value;

      if (!name) return alert("Please select an API name.");

      const response = await fetch("/api/add_key/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken"),
        },
        body: JSON.stringify({ name, key_1: key1, key_2: key2 }),
      });

      const data = await response.json();
      alert(data.message || data.error);
      if (response.ok) location.reload();
    });
  }

  // Password masking for API keys
  document.querySelectorAll('.api-key-input').forEach(input => {
    input.addEventListener('focus', function() {
      this.type = 'text';
    });
    input.addEventListener('blur', function() {
      this.type = 'password';
    });
  });
});

// ----- Backup Import/Export -----
let backupRetryTimeout;

function showProgressModal(title) {
  let modal = document.getElementById('backup-progress-modal');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'backup-progress-modal';
    modal.className = 'backup-modal-overlay';
    modal.innerHTML = `
      <div class="backup-modal-content">
        <h3 id="backup-modal-title" style="margin-top: 0; margin-bottom: 1rem;">${title}</h3>
        <div style="background: rgba(255,255,255,0.1); height: 20px; border-radius: 10px; overflow: hidden; margin-bottom: 1rem; position: relative;">
          <div id="backup-progress-bar" class="progress-animated" style="width: 0%; height: 100%; background-color: #4CAF50; transition: width 0.3s ease;"></div>
        </div>
        <p id="backup-status-text" style="margin-bottom: 1.5rem; font-size: 0.9rem; opacity: 0.9;">Initializing...</p>
        <button id="backup-cancel-btn" style="background: #dc3545; color: white; border: none; padding: 8px 20px; border-radius: 6px; cursor: pointer; font-weight: bold;">Cancel</button>
      </div>
    `;
    document.body.appendChild(modal);
  } else {
    document.getElementById('backup-modal-title').textContent = title;
    document.getElementById('backup-progress-bar').style.width = '0%';
    document.getElementById('backup-status-text').textContent = 'Initializing...';
  }

  modal.style.display = 'flex';
  void modal.offsetWidth; // Trigger reflow
  modal.classList.add('visible');

  const cancelBtn = document.getElementById('backup-cancel-btn');
  const progressBar = document.getElementById('backup-progress-bar');
  const statusText = document.getElementById('backup-status-text');
  cancelBtn.textContent = 'Cancel';
  statusText.style.whiteSpace = '';
  statusText.style.overflowWrap = '';
  let pollTimer = null;
  let pollController = null;
  let currentTaskId = null;
  let uploadCancel = null;
  let stopped = false;
  let message = 'Initializing…';
  let details = '';
  const startedAt = performance.now();
  const renderStatus = () => {
    const seconds = Math.floor((performance.now() - startedAt) / 1000);
    const elapsed = seconds >= 60 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s` : `${seconds}s`;
    statusText.textContent = `${message}${details ? `: ${details}` : ''} • ${elapsed} elapsed`;
  };
  renderStatus();
  const elapsedTimer = setInterval(renderStatus, 1000);

  const closeModal = () => {
    stopped = true;
    clearInterval(elapsedTimer);
    modal.classList.remove('visible');
    setTimeout(() => {
      modal.style.display = 'none';
    }, 300);
    clearTimeout(pollTimer);
    pollController?.abort();
  };

  function downloadBackup(taskId, retrySeconds) {
    const url = `/backup/download/${taskId}/`;
    const retryLink = document.getElementById('backup-retry-link');
    if (retryLink && retrySeconds > 0) {
      retryLink.href = url;
      retryLink.hidden = false;
      clearTimeout(backupRetryTimeout);
      backupRetryTimeout = setTimeout(() => { retryLink.hidden = true; }, retrySeconds * 1000);
    }
    window.location.href = url;
  }

  cancelBtn.onclick = () => {
    if (currentTaskId) {
      fetch(`/backup/cancel/${currentTaskId}/`);
    } else if (uploadCancel) {
      uploadCancel();
    }
    closeModal();
  };

  return {
    updateMessage: (msg) => {
      if (stopped) return;
      message = msg;
      details = '';
      renderStatus();
    },
    updateProgress: (percent, msg) => {
      if (stopped) return;
      progressBar.style.width = `${Math.max(0, Math.min(100, percent))}%`;
      message = msg;
      details = '';
      renderStatus();
    },
    setUploadCancel: (handler) => { uploadCancel = handler; },
    startPolling: (taskId, isDownload = true, successMsg = "Process completed successfully!") => {
      if (stopped) return;
      currentTaskId = taskId;
      uploadCancel = null;
      progressBar.style.width = '0%';
      message = 'Starting…';
      details = '';
      renderStatus();
      const poll = async () => {
        if (stopped) return;
        pollController = new AbortController();
        const timeout = setTimeout(() => pollController.abort(), 10000);
        let data;
        try {
          const response = await fetch(`/backup/status/${taskId}/`, { cache: 'no-store', signal: pollController.signal });
          if (stopped) return;
          if (response.status === 404) {
            closeModal();
            alert('This task is no longer available. The server may have restarted.');
            return;
          }
          if (!response.ok) throw new Error('Could not check task progress.');
          data = await response.json();
          if (!data?.status) throw new Error('Invalid task status.');
        } catch (error) {
          if (stopped) return;
          message = 'Reconnecting…';
          details = '';
          renderStatus();
          pollTimer = setTimeout(poll, 2000);
          return;
        } finally {
          clearTimeout(timeout);
          pollController = null;
        }
        if (stopped) return;

        if (data.error || data.status === 'error' || data.status === 'cancelled') {
          closeModal();
          if (data.api_error) ApiFeedback.notify(data.api_error);
          else if (data.status !== 'cancelled') alert(data.error || 'The task failed.');
          return;
        }
        progressBar.style.width = `${data.progress}%`;
        message = data.message || 'Processing';
        details = data.details || '';
        renderStatus();
        if (data.status !== 'completed') {
          pollTimer = setTimeout(poll, 1000);
          return;
        }
        if (data.failed_count > 0) {
          closeModal();
          ApiFeedback.notify({
            ...(data.api_error || {}),
            error: `${data.failed_count} item${data.failed_count === 1 ? '' : 's'} could not be refreshed.`,
          });
          return;
        }

        currentTaskId = null;
        clearInterval(elapsedTimer);
        statusText.textContent = 'Completed!';
        progressBar.style.width = '100%';
        const warnings = isDownload ? data.export_warnings : data.restore_warnings;
        const count = warnings?.missing_images || warnings?.file_shortfall;
        if (count) {
          const examples = warnings.missing_examples || [];
          const affected = warnings.missing_images ? 'image' : 'file';
          const lines = [`Backup ${isDownload ? 'created' : 'restored'} with ${count} missing ${affected}${count === 1 ? '' : 's'}.`];
          if (examples.length) lines.push('', ...examples);
          if (count > examples.length && examples.length) lines.push(`And ${count - examples.length} more.`);
          statusText.style.whiteSpace = 'pre-line';
          statusText.style.overflowWrap = 'anywhere';
          statusText.textContent = lines.join('\n');
          cancelBtn.textContent = 'Close';
          cancelBtn.onclick = isDownload ? closeModal : () => window.location.reload();
          if (isDownload) downloadBackup(taskId, data.download_retry_seconds);
          return;
        }

        pollTimer = setTimeout(() => {
          closeModal();
          if (isDownload) downloadBackup(taskId, data.download_retry_seconds);
          else {
            showNotification(successMsg);
            setTimeout(() => window.location.reload(), 1000);
          }
        }, 800);
      };
      pollTimer = setTimeout(poll, 1000);
    },
    close: closeModal
  };
}

const downloadBtn = document.getElementById("download-backup-btn");
if (downloadBtn) {
  downloadBtn.addEventListener("click", () => {
    const modal = showProgressModal("Creating Backup");
    fetch("/backup/export/")
      .then(res => res.json())
      .then(data => {
        if (data.task_id) {
          modal.startPolling(data.task_id, true);
        } else {
          alert("Failed to start backup.");
          modal.close();
        }
      })
      .catch(err => {
        console.error(err);
        alert("Error starting backup.");
        modal.close();
      });
  });
}

const uploadBtn = document.getElementById("upload-backup-btn");
const uploadInput = document.getElementById("upload-backup-input");

if (uploadBtn && uploadInput) {
  uploadBtn.addEventListener("click", () => {
    uploadInput.click();
  });

  uploadInput.addEventListener("change", function () {
    const file = this.files[0];
    if (!file) return;

    const modal = showProgressModal("Restoring Backup");
    modal.updateMessage("Uploading backup file... Please wait.");

    const formData = new FormData();
    formData.append("backup_file", file);
    const csrftoken = getCookie("csrftoken");

    // XMLHttpRequest exposes upload progress; fetch does not provide it here.
    const request = new XMLHttpRequest();
    request.open('POST', '/backup/import/');
    request.setRequestHeader('X-CSRFToken', csrftoken);
    request.responseType = 'json';
    modal.setUploadCancel(() => request.abort());
    request.upload.onprogress = event => {
      if (!event.lengthComputable || event.total <= 0) return;
      const unit = event.total >= 1024 ** 3 ? 'GB' : 'MB';
      const divisor = unit === 'GB' ? 1024 ** 3 : 1024 ** 2;
      const transferred = `${(event.loaded / divisor).toFixed(1)} / ${(event.total / divisor).toFixed(1)} ${unit}`;
      modal.updateProgress(event.loaded / event.total * 100, `Uploading backup: ${transferred}`);
    };
    request.upload.onload = () => {
      modal.updateProgress(100, 'Upload sent. Waiting for the server…');
    };
    request.onload = () => {
      const data = request.response;
      if (request.status >= 200 && request.status < 300 && data?.task_id) {
        modal.startPolling(data.task_id, false, 'Backup restored successfully!');
      } else {
        alert(data?.error || 'Upload failed.');
        modal.close();
      }
    };
    request.onerror = () => {
      alert('Backup upload failed.');
      modal.close();
    };
    request.onloadend = () => { uploadInput.value = ''; };
    request.send(formData);
  });
}

// ----- Refresh Functionality -----
const refreshAllBtn = document.getElementById("refresh-all-btn");
if (refreshAllBtn) {
  refreshAllBtn.addEventListener("click", () => {
    startRefresh("all", "Refreshing All Items");
  });
}

document.querySelectorAll(".refresh-type-btn").forEach(btn => {
  btn.addEventListener("click", (e) => {
    const mediaType = e.target.closest('.refresh-type-btn').dataset.type;
    const displayType = mediaType === 'tvshows' ? 'TV Shows' : mediaType.charAt(0).toUpperCase() + mediaType.slice(1);
    const title = `Refreshing ${displayType}`;
    startRefresh(mediaType, title);
  });
});

function startRefresh(mediaType, title) {
  // Extract which checkboxes the user has selected
  const selectedFields = Array.from(document.querySelectorAll('.refresh-field-checkbox:checked')).map(cb => cb.value);

  const modal = showProgressModal(title);
  modal.updateMessage("Initializing refresh... Please wait.");
  
  fetch("/settings/refresh-data/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCookie("csrftoken"),
    },
    body: JSON.stringify({ media_type: mediaType, fields: selectedFields }),
  })
    .then(res => res.json())
    .then(data => {
      if (data.task_id) {
        modal.startPolling(data.task_id, false, "Refresh completed successfully!");
      } else {
        alert(data.error || "Failed to start refresh.");
        modal.close();
      }
    })
    .catch(err => {
      console.error(err);
      alert("Error starting refresh.");
      modal.close();
    });
}

// ----- Tab Functionality & API Status Checks -----
const API_CONFIG = {
  tmdb: { name: "TMDB", desc: "Movies, TV" },
  anilist: { name: "AniList", desc: "Anime, Manga" },
  igdb: { name: "IGDB", desc: "Games" },
  openlib: { name: "OpenLibrary", desc: "Books" },
  musicbrainz: { name: "MusicBrainz", desc: "Music" }
};

const STATUS_CONFIG = {
  ok: { text: "Operational", class: "ok", color: "#10b981" },
  down: { text: "Down", class: "down", color: "#ef4444" },
  rate_limited: { text: "Rate Limited", class: "rate_limited", color: "#f59e0b" },
  missing_key: { text: "Missing Key", class: "missing_key", color: "#6b7280" },
  invalid_key: { text: "Invalid Key", class: "invalid_key", color: "#6b7280" },
  auth_error: { text: "Auth Error", class: "auth_error", color: "#ef4444" },
};

function renderApiStatuses(statuses) {
  const container = document.getElementById("api-status-container");
  container.innerHTML = "";
  
  for (const [key, config] of Object.entries(API_CONFIG)) {
      const statusKey = statuses[key] || "down";
      const cfg = STATUS_CONFIG[statusKey] || STATUS_CONFIG["down"];
      
      const div = document.createElement("div");
      div.className = "api-status-item";
      div.innerHTML = `
          <div class="api-status-name">${config.name}</div>
          <div style="font-size: 0.75rem; color: var(--text-primary); margin-top: -0.4rem;">${config.desc}</div>
          <div class="api-status-indicator" style="color: ${cfg.color}">
              <div class="status-dot ${cfg.class}"></div>
              ${cfg.text}
          </div>
      `;
      container.appendChild(div);
  }
}

function updateTimestampText(ms) {
  const d = new Date(ms);
  document.getElementById("api-status-timestamp").textContent = `Last checked: ${d.toLocaleTimeString([], {hour: '2-digit', minute:'2-digit', hour12: false})}`;
}

function checkApiStatusIfNeeded(force = false) {
  const container = document.getElementById("api-status-container");
  const timestampEl = document.getElementById("api-status-timestamp");
  
  const lastCheck = localStorage.getItem("apiStatusLastCheck");
  const cachedData = localStorage.getItem("apiStatusData");
  const now = Date.now();
  
  // 10 minutes cache (600,000 ms)
  if (!force && lastCheck && cachedData && (now - parseInt(lastCheck)) < 600000) {
      renderApiStatuses(JSON.parse(cachedData));
      updateTimestampText(parseInt(lastCheck));
      return;
  }
  
  // Show loading state
  container.innerHTML = '<div class="api-status-loading"><div class="spinner"></div><p style="margin-top:1rem; color: var(--text-secondary);">Pinging APIs...</p></div>';
  timestampEl.textContent = "Checking...";
  
  fetch("/api/status-check/")
    .then(res => res.json())
    .then(data => {
        localStorage.setItem("apiStatusLastCheck", now.toString());
        localStorage.setItem("apiStatusData", JSON.stringify(data.statuses));
        renderApiStatuses(data.statuses);
        updateTimestampText(now);
    })
    .catch(err => {
        container.innerHTML = '<div class="api-status-loading" style="color:#ef4444;">Failed to check API status.</div>';
        timestampEl.textContent = "Error";
    });
}

// A failure link always opens the Information tab with a fresh status check.
document.addEventListener('DOMContentLoaded', () => {
  if (new URLSearchParams(location.search).get('api_status') === '1') {
    checkApiStatusIfNeeded(true);
    document.getElementById('api-status')?.scrollIntoView({ block: 'start' });
  }
});

// Bind the Check Now button
document.getElementById("refresh-api-status-btn")?.addEventListener("click", () => {
  checkApiStatusIfNeeded(true);
});

// Tab Switcher
document.querySelectorAll(".tab-button").forEach(button => {
  button.addEventListener("click", () => {
    const tabId = button.dataset.tab;
    
    // Remove active class from all tabs and content
    document.querySelectorAll(".tab-button").forEach(btn => btn.classList.remove("active"));
    document.querySelectorAll(".tab-content").forEach(content => content.classList.remove("active"));
    
    // Add active class to clicked tab and corresponding content
    button.classList.add("active");
    document.getElementById(tabId).classList.add("active");

    // Trigger API check ONLY when the info tab opens
    if (tabId === "information") {
        checkApiStatusIfNeeded(false);
    }
  });
});

document.addEventListener("DOMContentLoaded", function() {
  function savePreferences() {
    const showDate = document.getElementById("show-date-field").checked;
    const showRepeats = document.getElementById("show-repeats-field").checked;
    const showCollections = document.getElementById("show-collections-field").checked;

    fetch("/settings/update_preferences/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCookie("csrftoken"),
      },
      body: JSON.stringify({
        show_date_field: showDate,
        show_repeats_field: showRepeats,
        show_collections_field: showCollections,
      }),
    })
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        showNotification("Edit modal preferences updated!");
      } else {
        alert("Failed to save preferences.");
      }
    });
  }

  const dateField = document.getElementById("show-date-field");
  const repeatsField = document.getElementById("show-repeats-field");
  const collectionsField = document.getElementById("show-collections-field");

  function updateHoverTitle(checkbox, fieldName) {
    const label = checkbox.closest('.preference-toggle-label');
    if (label) {
      label.title = checkbox.checked ? `Hide ${fieldName} field` : `Show ${fieldName} field`;
    }
  }

  if (dateField) {
    dateField.addEventListener("change", function() {
      savePreferences();
      updateHoverTitle(this, "Activity Date");
    });
  }
  if (repeatsField) {
    repeatsField.addEventListener("change", function() {
      savePreferences();
      updateHoverTitle(this, "Repeats");
    });
  }
  if (collectionsField) {
    collectionsField.addEventListener("change", function() {
      savePreferences();
      updateHoverTitle(this, "Collections");
    });
  }
});

// Update tooltip text dynamically for checkboxes
document.addEventListener("DOMContentLoaded", function() {
  const checkboxes = document.querySelectorAll('.toggle-visible');
  
  checkboxes.forEach(checkbox => {
    checkbox.addEventListener('change', function() {
      this.setAttribute('data-tooltip', this.checked ? 'Hide' : 'Show');
    });
  });

  // Version checking
  checkVersions();
});

function checkVersions() {
  fetch('/api/version_info/')
    .then(response => response.json())
    .then(data => {
      const currentVersionEl = document.getElementById('current-version');
      const latestVersionEl = document.getElementById('latest-version');
      
      currentVersionEl.innerHTML = `<a href="https://github.com/mihail-pop/media-journal/releases/tag/${data.current_version}" target="_blank" style="text-decoration: none;">${data.current_version}</a>`;
      latestVersionEl.innerHTML = `<a href="https://github.com/mihail-pop/media-journal/releases/tag/${data.latest_version}" target="_blank" style="text-decoration: none;">${data.latest_version}</a>`;
      
      const status = document.getElementById('update-status');
      if (data.current_version === data.latest_version) {
        status.innerHTML = '<a href="https://github.com/mihail-pop/media-journal/releases" target="_blank" style="color: #4CAF50; text-decoration: none;">✓ You have the latest version</a>';
      } else {
        status.innerHTML = '<a href="https://github.com/mihail-pop/media-journal/releases" target="_blank" style="color: #ff9800; text-decoration: none;">↻ Update available</a>';
      }
    })
    .catch(() => {
      document.getElementById('current-version').textContent = 'Unknown';
      document.getElementById('latest-version').textContent = 'Unable to check';
    });
}

// Theme switching functionality
document.addEventListener("DOMContentLoaded", function() {
  const themeOptions = document.querySelectorAll('.theme-option:not(.disabled)');
  
  themeOptions.forEach(option => {
    option.addEventListener('click', function() {
      const theme = this.dataset.theme;
      
      // Apply theme immediately
      document.documentElement.setAttribute('data-theme', theme);
      
      // Update active state
      themeOptions.forEach(opt => opt.classList.remove('active'));
      this.classList.add('active');
      
      // Save theme to backend
      fetch('/settings/update_theme/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCookie('csrftoken'),
        },
        body: JSON.stringify({ theme_mode: theme }),
      })
      .then(response => response.json())
      .then(data => {
        if (data.success) {
          showNotification('Theme updated successfully!');
        } else {
          alert('Failed to update theme.');
        }
      })
      .catch(err => {
        alert('Request failed.');
      });
    });
  });
});
