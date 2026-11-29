(() => {
  const message = 'MusicBrainz is busy. Retrying…';

  function retryDelay(retryAfter, attempt) {
    if (!retryAfter || attempt >= 2) return null;
    const requestedDelay = /^\d+(?:\.\d+)?$/.test(retryAfter)
      ? Number(retryAfter) * 1000 : Date.parse(retryAfter) - Date.now();
    const delay = Math.max(1500 * 2 ** attempt, Number.isFinite(requestedDelay) ? requestedDelay : 0);
    // Leave longer provider cooldowns to manual retry.
    return delay <= 8000 ? delay + Math.random() * 600 : null;
  }

  function waitForRetry(delay, signal) {
    return new Promise(resolve => {
      const finish = () => {
        clearTimeout(timer);
        signal.removeEventListener('abort', finish);
        resolve();
      };
      const timer = setTimeout(finish, delay);
      signal.addEventListener('abort', finish, { once: true });
    });
  }

  function isBusy(response) {
    return [429, 503].includes(response.status) && response.headers.get('X-Media-Journal-Retry') === 'musicbrainz';
  }

  async function fetchWithRetry(url, options, onRetry) {
    const controller = options.signal ? null : new AbortController();
    const signal = options.signal || controller.signal;
    const cancel = () => controller.abort();
    if (controller) window.addEventListener('pagehide', cancel, { once: true });
    try {
      for (let attempt = 0; ; attempt++) {
        signal.throwIfAborted();
        const response = await fetch(url, { ...options, signal, cache: 'no-store' });
        // Only an explicit app response allows us to repeat a save request.
        if (!isBusy(response)) return response;
        const delay = retryDelay(response.headers.get('Retry-After'), attempt);
        if (delay === null) return response;
        signal.throwIfAborted();
        onRetry(message);
        await waitForRetry(delay, signal);
      }
    } finally {
      if (controller) window.removeEventListener('pagehide', cancel);
    }
  }

  window.MusicBrainzRetry = { fetch: fetchWithRetry, isBusy };

  document.addEventListener('DOMContentLoaded', () => {
    const failedDetail = document.querySelector('[data-musicbrainz-retry-after]');
    const { musicbrainzDetailAttempt, ...previousState } = history.state || {};
    if (!failedDetail) {
      if (musicbrainzDetailAttempt !== undefined) history.replaceState(previousState, '');
      return;
    }

    // Keep the retry budget on this history entry across a normal page reload.
    failedDetail.querySelector('[data-musicbrainz-manual-retry]').addEventListener('click', event => {
      event.preventDefault();
      history.replaceState(previousState, '');
      location.reload();
    });

    const attempt = musicbrainzDetailAttempt || 0;
    const delay = retryDelay(failedDetail.dataset.musicbrainzRetryAfter, attempt);
    if (delay === null) return;

    const notice = ApiFeedback.progress(message);
    failedDetail.hidden = true;
    const showError = () => {
      failedDetail.hidden = false;
      notice.remove();
    };
    const timer = setTimeout(() => {
      try {
        history.replaceState({ ...previousState, musicbrainzDetailAttempt: attempt + 1 }, '');
        location.reload();
      } catch (error) {
        showError();
      }
    }, delay);
    window.addEventListener('pagehide', () => clearTimeout(timer), { once: true });
    window.addEventListener('pageshow', event => { if (event.persisted) showError(); });
  });
})();
