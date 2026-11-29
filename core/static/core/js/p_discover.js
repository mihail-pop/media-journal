document.addEventListener('DOMContentLoaded', () => {
  
  let currentPage = 1;
  const initialTypeBtn = document.querySelector('.type-btn.active');
  let currentType = initialTypeBtn ? initialTypeBtn.dataset.type : 'movie';
  let isLoading = false;
  let loadController = null;
  let hasMorePages = true;
  let failedPage = null;
  const apiErrorBox = document.getElementById('discover-api-error');
  let pageCache = new Map();
  const renderedItems = new Set();
  const cardStates = new WeakMap();
  
  const cardGrid = document.getElementById('card-view');

  const searchInput = document.getElementById('search-input');
  
  // Filter elements
  const typeButtons = document.querySelectorAll('.type-btn');
  const tmdbFilters = document.getElementById('tmdb-filters');
  const anilistFilters = document.getElementById('anilist-filters');
  const igdbFilters = document.getElementById('igdb-filters');
  const openlibFilters = document.getElementById('openlib-filters');
  const musicbrainzFilters = document.getElementById('musicbrainz-filters');
  
  const filterSections = {
    movie: tmdbFilters, tv: tmdbFilters,
    anime: anilistFilters, manga: anilistFilters,
    game: igdbFilters, book: openlibFilters, music: musicbrainzFilters,
  };
  const yearInputIds = {
    movie: 'tmdb-year-input', tv: 'tmdb-year-input',
    anime: 'season-year-input', manga: 'season-year-input',
    game: 'igdb-year-input', book: 'openlib-year-input', music: 'musicbrainz-year-input',
  };
  const freeToPlayButton = document.getElementById('igdb-free-to-play');

  function getActiveFilters() {
    const filters = { type: currentType, page: currentPage };
    if (searchInput.value.trim()) filters.q = searchInput.value.trim();

    const section = filterSections[currentType];
    const activeSort = section.querySelector('.sort-btn.active');
    if (activeSort) filters.sort = activeSort.dataset.sort;

    section.querySelectorAll('.custom-select-trigger[data-param]').forEach(trigger => {
      if (currentType === 'manga' && trigger.dataset.param === 'season') return;
      if (trigger.dataset.value) filters[trigger.dataset.param] = trigger.dataset.value;
    });

    const yearInput = document.getElementById(yearInputIds[currentType]);
    if (yearInput?.value && yearInput.closest('.year-filter').style.display !== 'none') {
      filters.year = yearInput.value;
    }
    if (currentType === 'game' && freeToPlayButton.getAttribute('aria-checked') === 'true') {
      filters.free_to_play = 'true';
    }
    return filters;
  }

  function updateURL(filters) {
    const params = new URLSearchParams();
    
    Object.keys(filters).forEach(key => {
      if (filters[key] && key !== 'page') {
        params.set(key, filters[key]);
      }
    });
    
    if (currentPage > 1) params.set('page', currentPage);
    
    const newURL = window.location.pathname + (params.toString() ? '?' + params.toString() : '');
    window.history.replaceState({ scrollPosition: window.scrollY }, '', newURL);
  }
  
  function setDropdownValue(trigger, value) {
    const options = [...trigger.closest('.custom-select-wrapper').querySelectorAll('.custom-option')];
    const option = options.find(option => option.dataset.value === value && (
      !option.dataset.for || option.dataset.for === 'all' || option.dataset.for === currentType
    )) || options.find(option => option.dataset.value === '');
    trigger.dataset.value = option.dataset.value;
    trigger.textContent = option.textContent;
    options.forEach(item => item.classList.toggle('selected', item === option));
  }

  function updateYearVisibility() {
    const rules = [
      ['tmdb-year-input', tmdbFilters.querySelector('.sort-btn.active')?.dataset.sort === 'popularity.desc'],
      ['season-year-input', document.getElementById('anilist-status-select').dataset.value !== 'NOT_YET_RELEASED'],
      ['igdb-year-input', igdbFilters.querySelector('.sort-btn.active')?.dataset.sort !== 'hypes'],
    ];
    rules.forEach(([id, visible]) => {
      const input = document.getElementById(id);
      input.closest('.year-filter').style.display = visible ? 'block' : 'none';
      if (!visible) input.value = '';
    });
  }

  function restoreFromURL() {
    const params = new URLSearchParams(window.location.search);
    const urlType = params.get('type');
    if (Object.hasOwn(filterSections, urlType)) currentType = urlType;
    typeButtons.forEach(btn => btn.classList.toggle('active', btn.dataset.type === currentType));
    searchInput.value = params.get('q') || '';
    const page = Number(params.get('page'));
    currentPage = Number.isInteger(page) && page > 0 ? page : 1;

    const section = filterSections[currentType];
    const sort = params.get('sort');
    const sortButton = [...section.querySelectorAll('.sort-btn')].find(btn => btn.dataset.sort === sort);
    if (sortButton) {
      section.querySelectorAll('.sort-btn').forEach(btn => btn.classList.toggle('active', btn === sortButton));
    }
    section.querySelectorAll('.custom-select-trigger[data-param]').forEach(trigger => {
      setDropdownValue(trigger, params.get(trigger.dataset.param) || '');
    });
    const year = params.get('year') || '';
    document.getElementById(yearInputIds[currentType]).value = /^\d{4}$/.test(year) ? year : '';
    freeToPlayButton.setAttribute('aria-checked', currentType === 'game' && params.get('free_to_play') === 'true' ? 'true' : 'false');
    showFilterSection(currentType);
  }

  function resetFilters() {
    new Set(Object.values(filterSections)).forEach(section => {
      section.querySelectorAll('.sort-btn').forEach((btn, index) => btn.classList.toggle('active', index === 0));
    });
    document.querySelectorAll('.year-filter input').forEach(input => { input.value = ''; });
    document.querySelectorAll('.custom-select-trigger').forEach(trigger => setDropdownValue(trigger, ''));
    freeToPlayButton.setAttribute('aria-checked', 'false');
    closeDropdowns();
    updateYearVisibility();
  }

  function showFilterSection(type) {
    new Set(Object.values(filterSections)).forEach(section => { section.style.display = 'none'; });
    filterSections[type].style.display = 'block';
    document.querySelectorAll('#tmdb-filters .custom-option[data-for]').forEach(option => {
      option.style.display = option.dataset.for === type || option.dataset.for === 'all' ? '' : 'none';
    });
    document.getElementById('anime-season-group').style.display = type === 'anime' ? 'block' : 'none';
    updateYearVisibility();
  }

  function renderSavedState(card, saved) {
    const state = cardStates.get(card);
    const btn = card.querySelector('.add-to-list-btn');
    state.saved = saved;
    state.item.in_list = saved;
    btn.classList.toggle('in-list', saved);
    btn.classList.toggle('not-in-list', !saved);
    btn.disabled = saved;
    if (saved) btn.textContent = '✓';
    else {
      const symbol = document.createElement('span');
      symbol.className = 'discover-add-symbol';
      symbol.textContent = '+';
      btn.replaceChildren(symbol);
    }
    btn.style.display = !saved && card.matches(':hover') ? 'block' : 'none';
  }

  function refreshCardState(card) {
    const state = cardStates.get(card);
    if (state.saving) return;
    if (state.checking) return state.checking;
    const btn = card.querySelector('.add-to-list-btn');
    const version = state.version;
    btn.disabled = true;
    let request;
    request = (async () => {
      try {
        const params = new URLSearchParams({ source: state.item.source || getSourceFromMediaType(state.item.media_type),
          source_id: state.item.id, media_type: state.item.media_type });
        if (state.item.mal_id) params.set('mal_id', state.item.mal_id);
        const response = await fetch('/api/check_in_list/?' + params, { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok || typeof data.in_list !== 'boolean') throw new Error('Invalid saved state.');
        // A previous read must not overwrite a newer Add or Back action.
        if (state.version !== version) return;
        state.stale = false;
        renderSavedState(card, data.in_list);
      } catch (_) {
        if (state.version === version) btn.disabled = state.saved;
      } finally {
        if (state.checking === request) state.checking = null;
      }
    })();
    state.checking = request;
    return request;
  }

  function bindCard(card, item, stale) {
    const btn = card.querySelector('.add-to-list-btn');
    const saved = btn.classList.contains('in-list') || btn.textContent.trim() === '✓';
    cardStates.set(card, { item, key: [item.source || getSourceFromMediaType(item.media_type), item.media_type, item.id].join(':'),
      saved, stale, version: 0, checking: null, saving: false, timer: null });
    btn.style.removeProperty('background');
    renderSavedState(card, saved);
    card.addEventListener('mouseenter', event => {
      const state = cardStates.get(card);
      if (state.stale) refreshCardState(card);
      if (!btn.classList.contains('in-list')) btn.style.display = 'block';
      showTooltip(event, item);
    });
    card.addEventListener('mouseleave', () => { btn.style.display = 'none'; hideTooltip(); });
  }

  function refreshReturnedCards() {
    const visited = window.history.state?.viewedItem;
    for (const card of cardGrid.querySelectorAll('.card')) {
      const state = cardStates.get(card);
      if (!state) continue;
      clearTimeout(state.timer);
      state.timer = null;
      state.version++;
      state.checking = null;
      state.saving = false;
      state.stale = true;
      renderSavedState(card, state.saved);
      const rect = card.getBoundingClientRect();
      // Recheck the visited item immediately, and other cards only as needed.
      if (visited ? state.key === visited : rect.bottom > 0 && rect.top < window.innerHeight) refreshCardState(card);
    }
  }

  function safeImageUrl(value) {
    if (typeof value !== 'string' || !value) return null;
    try {
      const url = new URL(value, location.href);
      if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) return url.href;
    } catch (error) { /* Invalid provider image URL. */ }
    return null;
  }

  function createCard(item, saved = item.in_list === true, stale = false) {
    const card = document.createElement('div');
    card.className = 'card';
    card.dataset.type = item.media_type;

    const identity = encodeURIComponent(item.id);
    let linkUrl = '#';
    if (item.media_type === 'movie' || item.media_type === 'tv') {
      linkUrl = `/tmdb/${item.media_type}/${identity}/`;
    } else if (item.media_type === 'anime' || item.media_type === 'manga') {
      const source = item.source === 'anilist' ? 'anilist' : 'mal';
      linkUrl = `/${source}/${item.media_type}/${identity}/`;
    } else if (['game', 'book', 'music'].includes(item.media_type)) {
      linkUrl = `/${getSourceFromMediaType(item.media_type)}/${item.media_type}/${identity}/`;
    }

    const placeholder = '/static/core/img/placeholder.png';
    const link = document.createElement('a');
    link.className = 'card-link';
    link.href = linkUrl;
    const image = document.createElement('img');
    image.loading = 'lazy';
    image.alt = item.title || '';
    image.addEventListener('error', () => { image.src = placeholder; }, { once: true });
    image.src = safeImageUrl(item.poster_path) || placeholder;
    const button = document.createElement('button');
    button.className = 'add-to-list-btn';
    button.type = 'button';
    button.classList.toggle('in-list', saved);
    const title = document.createElement('div');
    title.className = 'card-title';
    title.textContent = item.title || '';
    link.append(image, button);
    card.append(link, title);
    bindCard(card, item, stale);
    return card;
  }

  function showTooltip(event, item) {
    hideTooltip();

    const tooltip = document.createElement('div');
    tooltip.className = 'hover-tooltip';
    const surface = document.createElement('div');
    surface.className = 'tooltip-surface';
    const backdropUrl = safeImageUrl(item.backdrop_path);
    if (backdropUrl) {
      const backdrop = document.createElement('div');
      backdrop.className = 'tooltip-backdrop';
      backdrop.style.setProperty('--tooltip-backdrop-image', `url(${JSON.stringify(backdropUrl)})`);
      surface.appendChild(backdrop);
    }

    const content = document.createElement('div');
    content.className = 'tooltip-content';

    function addLine(tag, text, className) {
      const line = document.createElement(tag);
      if (className) line.className = className;
      line.textContent = text;
      content.appendChild(line);
    }

    addLine('h3', item.title || '');
    if (item.score) addLine('div', `★ ${item.score}/10`, 'tooltip-score');
    if (item.release_date) {
      const formatted = new Date(item.release_date).toLocaleDateString('en-GB', {
        day: '2-digit', month: 'short', year: 'numeric',
      });
      addLine('div', formatted, 'tooltip-date');
    }
    if (Array.isArray(item.genres) && item.genres.length) {
      addLine('div', item.genres.slice(0, 3).join(', '), 'tooltip-genres');
    }
    if (item.next_airing && item.next_episode) {
      const prefix = item.next_episode.season ? `(S${item.next_episode.season}) ` : '';
      addLine('div', `${prefix}Episode ${item.next_episode.episode} airs ${item.next_airing}`, 'tooltip-next');
    }
    if (typeof item.overview === 'string' && item.overview) {
      const overview = item.overview.length > 200 ? item.overview.slice(0, 200) + '...' : item.overview;
      addLine('div', overview, 'tooltip-overview');
    }

    surface.appendChild(content);
    tooltip.appendChild(surface);
    document.body.appendChild(tooltip);
    const rect = event.currentTarget.getBoundingClientRect();
    tooltip.style.left = (rect.right + 10) + 'px';
    tooltip.style.top = (rect.top - 2) + 'px';
  }
  
  function hideTooltip() {
    const existing = document.querySelector('.hover-tooltip');
    if (existing) {
      existing.remove();
    }
  }
  
  async function runLoad(load) {
    loadController?.abort();
    const controller = new AbortController();
    loadController = controller;
    isLoading = true;
    try {
      await load(controller.signal);
    } finally {
      if (loadController === controller) {
        loadController = null;
        isLoading = false;
      }
    }
  }

  async function loadNextPage(filters, signal) {
    await loadPage(currentPage, filters, signal);
    if (!signal.aborted && failedPage === null) currentPage++;
  }

  async function loadUntilCards(filters, signal) {
    // Continue over fully filtered pages when there are no cards to scroll yet.
    while (!signal.aborted && hasMorePages && cardGrid.children.length === 0) {
      await loadNextPage(filters, signal);
    }
  }

  async function loadContent(reset = false) {
    if (isLoading && !reset) return;
    const filters = getActiveFilters();
    await runLoad(async signal => {
      if (reset) {
        failedPage = null;
        apiErrorBox.hidden = true;
        currentPage = 1;
        cardGrid.innerHTML = '';
        hasMorePages = true;
        pageCache.clear();
        renderedItems.clear();
      }

      await loadNextPage(filters, signal);
      if (reset && hasMorePages && failedPage === null && !signal.aborted) {
        await loadNextPage(filters, signal);
      }
      if (signal.aborted) return;
      updateURL(filters);
      await loadUntilCards(filters, signal);
    });
  }
  
  function appendDiscoverResults(items, stale = false) {
    items.forEach(item => {
      // The IGDB slug match can reappear on a later page of the normal search.
      const dedupeResult = item.source === 'tmdb' || item.source === 'igdb';
      const key = `${item.media_type}:${item.id}`;
      if (dedupeResult && renderedItems.has(key)) return;

      const card = createCard(item, item.in_list === true, stale || typeof item.in_list !== 'boolean');
      cardGrid.appendChild(card);
      if (dedupeResult) renderedItems.add(key);
    });
  }

  function hasMoreResults(data) {
    if (data.hasMore !== undefined) return data.hasMore;
    // A short page can still have more results after it; stop on an empty page.
    return data.results.length > 0;
  }

  async function loadPage(page, activeFilters, signal) {
    apiErrorBox.hidden = true;
    failedPage = null;
    const filters = { ...activeFilters, page };
    const cacheKey = JSON.stringify(filters);
    
    // Check cache first
    if (pageCache.has(cacheKey)) {
      const cachedData = pageCache.get(cacheKey);
      appendDiscoverResults(cachedData.results, true);
      hasMorePages = hasMoreResults(cachedData);
      return;
    }
    
    const url = `/discover/api/?${new URLSearchParams(filters)}`;
    const isMusic = filters.type === 'music';
    let notification;
    
    try {
      const response = isMusic
        ? await MusicBrainzRetry.fetch(url, { signal }, message => { notification ??= ApiFeedback.progress(message); })
        : await fetch(url, { signal });
      const data = await ApiFeedback.readResponse(response, filters.type);
      if (signal.aborted) return;
      
      // Cache the data
      pageCache.set(cacheKey, data);
      
      appendDiscoverResults(data.results);
      
      hasMorePages = hasMoreResults(data);
      
    } catch (error) {
      if (signal.aborted) return;
      failedPage = page;
      hasMorePages = false;
      apiErrorBox.hidden = false;
      ApiFeedback.render(apiErrorBox, error, filters.type, { retryFirst: isMusic, retry: async () => {
        if (isLoading || failedPage === null) return;
        await runLoad(async retrySignal => {
          currentPage = failedPage;
          await loadNextPage(activeFilters, retrySignal);
          if (retrySignal.aborted || failedPage !== null) return;
          updateURL(activeFilters);
          await loadUntilCards(activeFilters, retrySignal);
        });
      } });
    } finally {
      notification?.remove();
    }
  }
  
  // Event listeners
  typeButtons.forEach(btn => {
    btn.addEventListener('click', () => {
      if (isLoading) return; // Prevent clicking while loading
      
      typeButtons.forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      currentType = btn.dataset.type;
      
      // Clear search input on section change
      searchInput.value = '';
      
      // Reset all filters when switching media types
      resetFilters();
      
      showFilterSection(currentType);
      loadContent(true);
    });
  });
  
  // Filter button handlers
  document.addEventListener('click', (e) => {
    if (e.target.matches('.sort-btn')) {
      if (isLoading) return;
      const group = e.target.closest('.filter-group');
      group.querySelectorAll('.sort-btn').forEach(btn => btn.classList.toggle('active', btn === e.target));
      updateYearVisibility();
      loadContent(true);
    }

    // Add to list button handler
    if (e.target.matches('.add-to-list-btn')) {
      e.preventDefault();
      e.stopPropagation();
      
      const btn = e.target;
      
      const rawItem = cardStates.get(btn.closest('.card'))?.item;
      if (!rawItem) return;
      
      const payload = {
        source: rawItem.source,
        source_id: rawItem.id,
        media_type: rawItem.media_type,
        title: rawItem.title,
        cover_url: rawItem.poster_path
      };

      if (rawItem.mal_id) {
        payload.mal_id = rawItem.mal_id;
      }
      
      addToList(payload, btn);
    }
  });
  
  // Input handlers
  let searchTimeout;
  searchInput.addEventListener('input', () => {
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(() => loadContent(true), 500);
  });
  
  document.querySelectorAll('#season-year-input, #tmdb-year-input, #igdb-year-input, #openlib-year-input, #musicbrainz-year-input').forEach(input => {
    input.addEventListener('input', (e) => {
      e.target.value = e.target.value.replace(/[^0-9]/g, '').slice(0, 4);
      
      clearTimeout(searchTimeout);
      if (e.target.value.length === 4 || e.target.value.length === 0) {
        searchTimeout = setTimeout(() => loadContent(true), 500);
      }
    });
  });
  
  // Single-selection dropdowns share the same open/close behavior.
  function closeDropdowns() {
    document.querySelectorAll('.custom-options.open').forEach(list => list.classList.remove('open'));
    document.querySelectorAll('.custom-select-trigger').forEach(trigger => trigger.setAttribute('aria-expanded', 'false'));
  }

  document.querySelectorAll('.custom-select-trigger').forEach(trigger => {
    trigger.addEventListener('click', (e) => {
      e.stopPropagation();
      const opening = trigger.getAttribute('aria-expanded') !== 'true';
      closeDropdowns();
      if (!opening) return;
      const wrapper = trigger.closest('.custom-select-wrapper');
      const rect = trigger.getBoundingClientRect();
      const spaceBelow = window.innerHeight - rect.bottom;
      wrapper.classList.toggle('drop-up', spaceBelow < 220 && rect.top > spaceBelow);
      wrapper.querySelector('.custom-options').classList.add('open');
      trigger.setAttribute('aria-expanded', 'true');
    });
  });

  document.querySelectorAll('.custom-option').forEach(option => {
    option.addEventListener('click', () => {
      if (isLoading) return;
      const trigger = option.closest('.custom-select-wrapper').querySelector('.custom-select-trigger');
      setDropdownValue(trigger, option.dataset.value);
      closeDropdowns();
      updateYearVisibility();
      loadContent(true);
    });
  });

  freeToPlayButton.addEventListener('click', () => {
    if (isLoading) return;
    const selected = freeToPlayButton.getAttribute('aria-checked') === 'true';
    freeToPlayButton.setAttribute('aria-checked', String(!selected));
    loadContent(true);
  });

  document.addEventListener('click', closeDropdowns);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      const trigger = document.querySelector('.custom-select-trigger[aria-expanded="true"]');
      closeDropdowns();
      trigger?.focus();
    }
  });

  // Infinite scroll
  window.addEventListener('scroll', () => {
    const cardGridRect = cardGrid.getBoundingClientRect();
    const cardGridBottom = cardGridRect.bottom;
    const viewportHeight = window.innerHeight;
    
    if (cardGridBottom <= viewportHeight + 400) {
      if (hasMorePages && !isLoading) {
        loadContent();
      }
    }
  });
  
  // Helper function to get source from media type
  function getSourceFromMediaType(mediaType) {
    if (mediaType === 'movie' || mediaType === 'tv') {
      return 'tmdb';
    } else if (mediaType === 'anime' || mediaType === 'manga') {
      return 'mal';
    } else if (mediaType === 'game') {
      return 'igdb';
    } else if (mediaType === 'book') {
      return 'openlib';
    } else if (mediaType === 'music') {
      return 'musicbrainz';
    }
    return '';
  }
  
  // Add to list function
  async function addToList(itemData, btn) {
    const card = btn.closest('.card');
    const state = cardStates.get(card);
    if (btn.disabled || state.saving) return;
    const version = ++state.version;
    state.saving = true;
    const originalContent = [...btn.childNodes];
    btn.textContent = '...';
    btn.disabled = true;
    const isMusic = itemData.source === 'musicbrainz';
    let notification;
    let retry;

    try {
      const url = '/api/add_to_list/';
      const options = {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': document.querySelector('input[name=csrfmiddlewaretoken]').value
        },
        body: JSON.stringify(itemData)
      };
      const response = isMusic
        ? await MusicBrainzRetry.fetch(url, options, message => { notification ??= ApiFeedback.progress(message); })
        : await fetch(url, options);
      if (isMusic && MusicBrainzRetry.isBusy(response)) retry = () => addToList(itemData, btn);
      
      const data = await ApiFeedback.readResponse(response, itemData.source);
      if (state.version !== version) return;
      
      if (response.ok && (data.success || data.message)) {
        btn.textContent = '✓';
        state.saved = true;
        state.stale = false;
        state.timer = setTimeout(() => {
          state.saving = false;
          state.timer = null;
          renderSavedState(card, true);
        }, 1000);
      } else {
        state.saving = false;
        btn.replaceChildren(...originalContent);
        btn.disabled = false;
        ApiFeedback.notify({ error: data.error || 'Failed to add item.' }, itemData.source);
      }
    } catch (error) {
      if (state.version !== version) return;
      state.saving = false;
      if (error.apiError?.error_code === 'already_saved') {
        state.stale = false;
        renderSavedState(card, true);
        return;
      }
      btn.replaceChildren(...originalContent);
      btn.disabled = false;
      if (error.name !== 'AbortError') ApiFeedback.notify(error, itemData.source, { retry, retryFirst: true });
    } finally {
      notification?.remove();
    }
  }
  
  // Store page state before navigation
  document.addEventListener('click', (e) => {
    if (e.defaultPrevented || e.target.closest('.add-to-list-btn')) return;
    if (e.target.closest('.card-link')) {
      const state = cardStates.get(e.target.closest('.card'));
      window.history.replaceState({
        cards: [...cardGrid.children].map(card => {
          const { item, saved } = cardStates.get(card);
          return { item, saved };
        }),
        currentPage: currentPage,
        hasMorePages: failedPage !== null ? true : hasMorePages,
        failedPage: failedPage,
        viewedItem: state?.key,
        scrollPosition: window.scrollY
      }, '', window.location.href);
    }
  });
  
  window.addEventListener('popstate', (e) => {
    if (e.state?.scrollPosition !== undefined) {
      setTimeout(() => window.scrollTo(0, e.state.scrollPosition), 100);
    }
  });

  window.addEventListener('pageshow', event => {
    if (event.persisted) { hideTooltip(); refreshReturnedCards(); }
  });
  
  // Initial load
  async function initialize() {
    restoreFromURL();
    showFilterSection(currentType);
    
    const state = window.history.state;
    if (Array.isArray(state?.cards) && state.cards.length) {
      currentPage = state.currentPage;
      hasMorePages = state.hasMorePages;
      // A failed page is retried after Back, never restored as a real end.
      if (state.failedPage) currentPage = state.failedPage;
      
      state.cards.forEach(({ item, saved }) => {
        if (item.source === 'tmdb' || item.source === 'igdb') {
          renderedItems.add(`${item.media_type}:${item.id}`);
        }
        cardGrid.appendChild(createCard(item, saved, false));
      });
      refreshReturnedCards();

      window.scrollTo(0, state.scrollPosition);
    } else if (currentPage > 1) {
      cardGrid.innerHTML = '';
      hasMorePages = true;
      const targetPage = currentPage;
      const filters = getActiveFilters();
      currentPage = 1;
      await runLoad(async signal => {
        while (currentPage <= targetPage && failedPage === null && !signal.aborted) {
          await loadNextPage(filters, signal);
        }
      });
    } else {
      loadContent(true);
    }
  }
  
  window.addEventListener('scroll', hideTooltip);
  
  initialize();

  // === MOBILE SIDEBAR TOGGLE ===
  const isTouch = window.matchMedia('(pointer: coarse)').matches;
  const isPortrait = window.matchMedia('(orientation: portrait)').matches;
  if (isTouch && isPortrait) {
    const sidebar = document.querySelector('.sidebar');
    const toggleBtn = document.createElement('button');
    toggleBtn.className = 'sidebar-toggle-btn';
    toggleBtn.innerHTML = '☰';
    toggleBtn.addEventListener('click', () => {
      sidebar.classList.toggle('sidebar-visible');
    });
    document.querySelector('.list-page-container').prepend(toggleBtn);

    // Close sidebar when clicking outside
    document.addEventListener('click', (e) => {
      if (!toggleBtn.contains(e.target) && !sidebar.contains(e.target)) {
        sidebar.classList.remove('sidebar-visible');
      }
    });

    // Close sidebar on Escape key
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        sidebar.classList.remove('sidebar-visible');
      }
    });
  }
});
