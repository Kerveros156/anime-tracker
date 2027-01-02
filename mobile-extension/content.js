/* Anime Tracker top-frame content script for Firefox Android.
 *
 * Detects the series/episode/chapter on WeebCentral and AnimePahe, detects
 * manga reader end state, sends observations to the background page, and
 * renders a touch-friendly shadow-DOM overlay/chip from the backend response.
 */
(() => {
  if (window.__atMobileContentLoaded) return;
  window.__atMobileContentLoaded = true;

  const inTop = (() => { try { return window.top === window; } catch (e) { return false; } })();
  if (!inTop) return;

  // This script is injected on every site so rotating AnimePahe domains work;
  // leave unrelated pages completely untouched.
  const pageHost = location.hostname.toLowerCase();
  if (!/(^|\.)weebcentral\.com$/.test(pageHost) && !/(^|\.)animepahe\.[a-z]+$/.test(pageHost)) {
    return;
  }

  const tabId = (() => {
    try {
      const existing = sessionStorage.getItem('at_mobile_tab_id');
      if (existing) return existing;
      const created = 't' + Math.random().toString(36).slice(2) + Date.now().toString(36);
      sessionStorage.setItem('at_mobile_tab_id', created);
      return created;
    } catch (e) {
      return 't' + Math.random().toString(36).slice(2) + Date.now().toString(36);
    }
  })();

  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  function cleanTitle(s, kind, fromPageTitle) {
    let text = norm(s).replace(/^(?:official|read first|read last|premium)\s+/i, '').trim();
    let hadNoise = false;
    for (let pass = 0; pass < 4; pass++) {
      const before = text;
      text = text
        .replace(/(?:\s*[|\u2022\u00b7\u2013\u2014-]\s*|\s+)(?:episode|ep|chapter|ch\.?)\s*#?\s*\d+(?:\.\d+)?(?:\s*(?:online|full|hd|sub|dub|english))?\s*$/i, '')
        .replace(/\s*[|\u2022\u00b7\u2013\u2014-]\s*\d+(?:\.\d+)?\s*(?:online|full|hd|sub|dub|english)\s*$/i, '')
        .replace(/(?:\s*[|\u2022\u00b7\u2013\u2014-]\s*|\s+)(?:watch|read)\s+online\s*$/i, '')
        .replace(/\s*[|\u2022\u00b7\u2013\u2014-]\s*(?:animepahe|weeb\s*central)(?:\.[a-z]+)?\s*$/i, '')
        .replace(/^\s*(?:animepahe|weeb\s*central)(?:\.[a-z]+)?\s*[|\u2022\u00b7\u2013\u2014-]\s*/i, '')
        .replace(/[\s|\u2022\u00b7\u2013\u2014-]+$/g, '')
        .trim();
      if (text === before) break;
      hadNoise = true;
    }
    // Action words belong to the site's page title, not the series title.
    // Only remove them when the text carried page-title noise (or came from a
    // page <title>), so a real title like "Read or Die" stays intact.
    if (kind === 'anime' && (hadNoise || fromPageTitle)) {
      text = text.replace(/^watch\s+/i, '').trim();
    }
    return text;
  }

  function seriesTitleFromPageTitle(raw, kind) {
    const parts = String(raw || '').split(/\s*[|\u2022\u00b7]\s*|\s+[\u2013\u2014-]\s+/).map(norm).filter(Boolean);
    for (const part of parts) {
      if (/(?:animepahe|weeb\s*central)/i.test(part)) continue;
      if (/(?:^|\b)(?:episode|ep|chapter|ch\.?)\s*#?\s*\d+/i.test(part)) continue;
      if (/^\d+(?:\.\d+)?\s*(?:online|full|hd|sub|dub|english)?$/i.test(part)) continue;
      if (/(?:watch|read)\s+online/i.test(part) && part.split(/\s+/).length <= 5) continue;
      const cleaned = cleanTitle(part, kind, true);
      if (cleaned) return cleaned;
    }
    return '';
  }
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function absoluteUrl(raw, base) {
    const value = String(raw || '').trim();
    if (!value) return '';
    try {
      const url = new URL(value, base || location.origin);
      if (url.protocol === 'http:' || url.protocol === 'https:') return url.href;
    } catch (e) {}
    return '';
  }

  function isBadImageUrl(raw, alt) {
    const s = String((raw || '') + ' ' + (alt || '')).toLowerCase();
    return /logo|favicon|icon|avatar|sprite|spinner|loading|badge/.test(s);
  }

  function normalizeCoverUrl(raw, base) {
    const abs = absoluteUrl(raw, base);
    if (!abs) return '';
    try {
      const url = new URL(abs);
      const host = url.hostname.toLowerCase();
      // AnimePahe rotates its player domains, but older poster CDN hosts stop
      // serving images once the site moves on.  The .com CDN still serves the
      // same poster paths.
      if (/^i\.animepahe\.[a-z]+$/i.test(host) && host !== 'i.animepahe.com') {
        url.hostname = 'i.animepahe.com';
      }
      return url.href;
    } catch (e) {
      return '';
    }
  }

  function extractCoverImage(root, base) {
    if (!root) return '';
    const metaSelectors = [
      'meta[property="og:image"]',
      'meta[name="og:image"]',
      'meta[name="twitter:image"]',
      'meta[property="twitter:image"]',
    ];
    for (const sel of metaSelectors) {
      let el = null;
      try { el = root.querySelector(sel); } catch (e) { el = null; }
      const raw = el && (el.getAttribute('content') || el.content);
      if (!raw || isBadImageUrl(raw, '')) continue;
      const abs = normalizeCoverUrl(raw, base);
      if (abs) return abs;
    }
    const imgSelectors = [
      '.anime-poster img', '.poster img', '.anime-cover img', '.cover img',
      'img.poster', 'img.anime-poster', 'img.cover',
      'img[src*="/posters/"]', 'img[data-src*="/posters/"]',
      'img[src*="/cover"]', 'img[data-src*="/cover"]',
      'main img', 'article img',
    ];
    for (const sel of imgSelectors) {
      let imgs = [];
      try { imgs = Array.from(root.querySelectorAll(sel)); } catch (e) { imgs = []; }
      for (const img of imgs) {
        const raw = img.getAttribute('src') || img.getAttribute('data-src') || img.getAttribute('data-lazy-src') || '';
        const alt = img.getAttribute('alt') || '';
        if (!raw || isBadImageUrl(raw, alt)) continue;
        const abs = normalizeCoverUrl(raw, base);
        if (abs) return abs;
      }
    }
    return '';
  }

  function mapSiteStatus(value) {
    const text = norm(String(value || '')).replace(/_/g, ' ').toLowerCase();
    if (!text) return '';
    if (text === 'releasing' || text === 'finished' || text === 'hiatus' || text === 'cancelled' || text === 'not yet released') {
      return text.toUpperCase().replace(/ /g, '_');
    }
    if (/\b(ongoing|publishing|airing|currently publishing|releasing)\b/.test(text)) return 'RELEASING';
    if (/\b(completed?|finished|ended|complete)\b/.test(text)) return 'FINISHED';
    if (/\b(hiatus|on hold|paused)\b/.test(text)) return 'HIATUS';
    if (/\b(cancelled|canceled|dropped|discontinued)\b/.test(text)) return 'CANCELLED';
    if (/\b(not yet released|upcoming|announced)\b/.test(text)) return 'NOT_YET_RELEASED';
    return '';
  }

  function statusFromText(root) {
    if (!root) return '';
    let text = '';
    try { text = norm((root.body ? root.body.textContent : root.textContent) || ''); } catch (e) { text = ''; }
    if (!text) return '';
    const m = text.match(/\bstatus\s*[:\-]\s*(not yet released|currently publishing|ongoing|publishing|completed|complete|finished|ended|airing|hiatus|on hold|paused|cancelled|canceled|dropped|upcoming|announced)/i);
    return m ? mapSiteStatus(m[1]) : '';
  }

  function extractSiteStatus(root, base) {
    if (!root) return '';
    try {
      const links = Array.from(root.querySelectorAll('a[href*="included_status="]'));
      for (const a of links) {
        try {
          const url = new URL(a.getAttribute('href') || '', base || location.origin);
          const mapped = mapSiteStatus(url.searchParams.get('included_status') || '');
          if (mapped) return mapped;
        } catch (e) {}
      }
    } catch (e) {}
    return statusFromText(root);
  }

  function latestUnitNumber(units) {
    let max = 0;
    for (const unit of units || []) {
      const n = Number(unit && unit.number);
      if (Number.isFinite(n) && n > 0) max = Math.max(max, Math.floor(n));
    }
    return max || null;
  }

  function mergeSeriesMeta() {
    const out = {};
    for (const meta of arguments) {
      if (!meta || typeof meta !== 'object') continue;
      if (!out.cover && meta.cover) out.cover = meta.cover;
      if (!out.status && meta.status) out.status = meta.status;
      if (!out.latestUnit && meta.latestUnit) out.latestUnit = meta.latestUnit;
    }
    return out;
  }

  function runtimeSend(message) {
    try {
      return browser.runtime.sendMessage(message).catch(() => null);
    } catch (e) {
      return Promise.resolve(null);
    }
  }

  // ------------------------------------------------------------ overlay / chip
  let currentOverlayKey = '';
  let overlayTimer = null;
  let overlayRetryTimer = null;
  let overlayRetries = 0;

  function ensureHost(id) {
    const parent = document.body || document.documentElement;
    if (!parent) return null;
    let host = document.getElementById(id);
    if (!host) {
      host = document.createElement('div');
      host.id = id;
      parent.appendChild(host);
    }
    return host;
  }

  function paintOverlay(overlay, key) {
    if (currentOverlayKey !== key) return false;
    const parent = document.body || document.documentElement;
    if (!parent) return false;
    const existing = document.getElementById('anime-tracker-overlay-host');
    if (!overlay) {
      if (existing) existing.remove();
      renderChipHost(true);
      return true;
    }
    const host = ensureHost('anime-tracker-overlay-host');
    if (!host) return false;
    host.style.cssText = 'position:fixed;z-index:2147483647;left:0;right:0;bottom:0;pointer-events:none;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;padding:10px 10px calc(10px + env(safe-area-inset-bottom, 0px));';
    const root = host.shadowRoot || host.attachShadow({ mode: 'open' });
    const tone = overlay.tone || 'brand';
    const accent = tone === 'success' ? '#047857' : tone === 'warn' ? '#b45309' : '#6d28d9';
    const bg = tone === 'success' ? '#ecfdf5' : tone === 'warn' ? '#fffbeb' : '#f5f3ff';
    root.innerHTML = '';
    const card = document.createElement('div');
    card.style.cssText = 'pointer-events:auto;max-width:460px;margin:0 auto;background:#fffdf8;border:2px solid #1a1a1a;border-radius:16px;box-shadow:0 14px 40px rgba(0,0,0,.32);overflow:hidden;color:#172018;';
    const head = document.createElement('div');
    head.style.cssText = 'padding:12px 15px 10px;background:' + bg + ';border-bottom:1.5px solid rgba(26,26,26,.14);';
    const brand = document.createElement('div');
    brand.textContent = 'Anime Tracker';
    brand.style.cssText = 'font-size:10px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:' + accent + ';margin-bottom:4px;';
    const titleEl = document.createElement('div');
    titleEl.textContent = overlay.title || '';
    titleEl.style.cssText = 'font-size:16px;font-weight:800;line-height:1.25;';
    head.append(brand, titleEl);
    const wrap = document.createElement('div');
    wrap.style.cssText = 'padding:12px 15px 14px;';
    if (overlay.body) {
      const body = document.createElement('div');
      body.textContent = overlay.body;
      body.style.cssText = 'font-size:13.5px;line-height:1.5;color:#3c463d;white-space:pre-wrap;';
      wrap.appendChild(body);
    }
    const actions = Array.isArray(overlay.actions) ? overlay.actions : [];
    if (actions.length) {
      const btnWrap = document.createElement('div');
      btnWrap.style.cssText = 'display:flex;flex-direction:column;gap:8px;margin-top:12px;';
      for (const act of actions) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = act.label || 'OK';
        btn.style.cssText = 'cursor:pointer;border-radius:11px;min-height:46px;padding:10px 13px;font-size:14px;font-weight:700;text-align:left;border:1.5px solid ' + (act.primary ? '#1a1a1a' : 'rgba(26,26,26,.3)') + ';background:' + (act.primary ? '#1a1a1a' : '#fffdf8') + ';color:' + (act.primary ? '#fffdf8' : '#172018') + ';touch-action:manipulation;';
        btn.addEventListener('click', (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          sendAction(act.id, act.value === undefined ? null : act.value);
        }, { passive: false });
        btnWrap.appendChild(btn);
      }
      wrap.appendChild(btnWrap);
    }
    card.append(head, wrap);
    root.appendChild(card);
    renderChipHost(false);
    return true;
  }

  function renderOverlay(overlay) {
    const nextKey = overlay ? JSON.stringify(overlay) : '';
    if (nextKey === currentOverlayKey && overlayRetryTimer === null) {
      if (overlay) {
        const existing = document.getElementById('anime-tracker-overlay-host');
        if (!existing || existing.shadowRoot === null) {
          // Host may have been removed by a navigation; repaint below.
        } else {
          return true;
        }
      } else {
        return true;
      }
    }
    currentOverlayKey = nextKey;
    overlayRetries = 0;
    if (overlayRetryTimer) { clearTimeout(overlayRetryTimer); overlayRetryTimer = null; }
    if (overlayTimer) { clearTimeout(overlayTimer); overlayTimer = null; }
    if (!overlay) {
      const existing = document.getElementById('anime-tracker-overlay-host');
      if (existing) existing.remove();
      renderChipHost(true);
      return true;
    }
    const tryPaint = () => {
      overlayRetryTimer = null;
      if (currentOverlayKey !== nextKey) return;
      if (!paintOverlay(overlay, nextKey)) {
        if (overlayRetries++ < 80) overlayRetryTimer = setTimeout(tryPaint, 80);
        return;
      }
      if (overlay.autoHideMs) {
        const ms = Number(overlay.autoHideMs) || 4200;
        overlayTimer = setTimeout(() => {
          currentOverlayKey = '';
          const el = document.getElementById('anime-tracker-overlay-host');
          if (el) el.remove();
          renderChipHost(true);
        }, ms);
      }
    };
    tryPaint();
    return true;
  }

  let latestResponse = null;
  let chipOpen = false;

  function renderChipHost(visible) {
    const host = document.getElementById('anime-tracker-chip-host');
    if (!host) return;
    host.style.display = visible ? '' : 'none';
  }

  function renderChip() {
    const entry = latestResponse && latestResponse.tracked ? latestResponse.entry : null;
    if (!entry) {
      const existing = document.getElementById('anime-tracker-chip-host');
      if (existing) existing.remove();
      return;
    }
    if (document.getElementById('anime-tracker-overlay-host')) {
      const existing = document.getElementById('anime-tracker-chip-host');
      if (existing) existing.style.display = 'none';
    }
    const parent = document.body || document.documentElement;
    if (!parent) return;
    let host = document.getElementById('anime-tracker-chip-host');
    if (!host) {
      host = document.createElement('div');
      host.id = 'anime-tracker-chip-host';
      host.style.cssText = 'position:fixed;z-index:2147483646;right:10px;bottom:calc(12px + env(safe-area-inset-bottom, 0px));pointer-events:auto;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;';
      parent.appendChild(host);
    }
    host.style.display = document.getElementById('anime-tracker-overlay-host') ? 'none' : '';
    const root = host.shadowRoot || host.attachShadow({ mode: 'open' });
    root.innerHTML = '';
    const wrap = document.createElement('div');
    wrap.style.cssText = 'display:flex;flex-direction:column;align-items:flex-end;gap:8px;max-width:min(360px,calc(100vw - 20px));';
    if (chipOpen) {
      const panel = document.createElement('div');
      panel.style.cssText = 'pointer-events:auto;background:#fffdf8;border:2px solid #1a1a1a;border-radius:14px;box-shadow:0 10px 30px rgba(0,0,0,.28);padding:12px 13px;color:#172018;min-width:230px;';
      const title = document.createElement('div');
      title.textContent = entry.title || 'Tracked title';
      title.style.cssText = 'font-size:14px;font-weight:800;line-height:1.25;';
      const meta = document.createElement('div');
      const total = entry.total_units ? '/' + entry.total_units : '';
      const unit = latestResponse.current_unit && latestResponse.current_unit.label ? ' • ' + latestResponse.current_unit.label : '';
      meta.textContent = 'Progress ' + entry.progress + total + unit;
      meta.style.cssText = 'margin-top:3px;font-size:12px;color:#55604f;';
      panel.append(title, meta);
      const current = latestResponse.current_unit;
      if (current && !current.completed) {
        const markBtn = document.createElement('button');
        markBtn.type = 'button';
        const noun = entry.media_type === 'ANIME' ? 'watched' : 'read';
        markBtn.textContent = 'Mark ' + (current.label || 'this unit') + ' ' + noun;
        markBtn.style.cssText = 'margin-top:10px;width:100%;min-height:44px;border-radius:10px;border:1.5px solid #1a1a1a;background:#1a1a1a;color:#fffdf8;font-size:13.5px;font-weight:700;cursor:pointer;touch-action:manipulation;';
        markBtn.addEventListener('click', (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          chipOpen = false;
          sendAction('manual_mark', null);
        }, { passive: false });
        panel.appendChild(markBtn);
      }
      const closeBtn = document.createElement('button');
      closeBtn.type = 'button';
      closeBtn.textContent = 'Close';
      closeBtn.style.cssText = 'margin-top:8px;width:100%;min-height:40px;border-radius:10px;border:1.5px solid rgba(26,26,26,.3);background:#fffdf8;color:#172018;font-size:13px;font-weight:600;cursor:pointer;touch-action:manipulation;';
      closeBtn.addEventListener('click', (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        chipOpen = false;
        renderChip();
      }, { passive: false });
      panel.appendChild(closeBtn);
      wrap.appendChild(panel);
    }
    const pill = document.createElement('button');
    pill.type = 'button';
    const total = entry.total_units ? '/' + entry.total_units : '';
    const label = latestResponse.current_unit && latestResponse.current_unit.label
      ? latestResponse.current_unit.label
      : entry.title;
    pill.textContent = 'AT • ' + label + ' • ' + entry.progress + total;
    pill.style.cssText = 'border:1.5px solid rgba(26,26,26,.45);border-radius:999px;min-height:38px;padding:0 12px;font-size:12px;font-weight:700;background:rgba(255,253,248,.94);color:#172018;box-shadow:0 3px 12px rgba(0,0,0,.2);max-width:calc(100vw - 20px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;cursor:pointer;touch-action:manipulation;';
    pill.addEventListener('click', (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      chipOpen = !chipOpen;
      renderChip();
    }, { passive: false });
    wrap.appendChild(pill);
    root.appendChild(wrap);
  }

  function updateChipFromResponse(response) {
    latestResponse = response;
    renderChip();
  }

  // ------------------------------------------------------------ messaging
  let observeSeq = 0;
  let actionSeq = 0;
  let lastObserveAt = 0;
  let observeTimer = null;
  let scheduledObserveTimer = null;
  let scheduledObserveDue = 0;
  let lastObserveState = '';
  let currentHrefKey = location.pathname + location.search;
  let currentReader = null;
  let readerEndKey = '';
  let readerEndSince = 0;
  let readerDwellTimer = null;
  const OBSERVE_MIN_GAP_MS = 900;
  const OBSERVE_IDLE_HEARTBEAT_MS = 3000;
  const READER_END_DWELL_MS = 1600;

  function isReaderComplete(reader) {
    return Boolean(
      reader &&
      reader.available &&
      reader.ready &&
      reader.atEnd &&
      (reader.scrolled || reader.dwelled)
    );
  }

  function clearReaderDwellTimer() {
    if (readerDwellTimer) {
      clearTimeout(readerDwellTimer);
      readerDwellTimer = null;
    }
  }

  // Recompute the reader state synchronously before any observation is sent.
  // Previously only the 1.5s tick refreshed it, so scrolling to the end and
  // immediately navigating/switching apps could lose a completed chapter.
  function refreshReaderState(now) {
    const ts = Number.isFinite(Number(now)) ? Number(now) : Date.now();
    const adapter = adapterFor();
    if (adapter !== 'weebcentral') {
      currentReader = null;
      readerEndKey = '';
      readerEndSince = 0;
      clearReaderDwellTimer();
      return currentReader;
    }
    currentReader = collectReader();
    if (currentReader && currentReader.ready && currentReader.atEnd) {
      const endKey = location.pathname + location.search;
      if (document.visibilityState === 'hidden') {
        const elapsedEnough = Boolean(
          readerEndKey === endKey &&
          readerEndSince &&
          ts - readerEndSince >= READER_END_DWELL_MS
        );
        currentReader.dwelled = elapsedEnough;
        clearReaderDwellTimer();
        if (!elapsedEnough) {
          // Do not accrue dwell time while the tab/app is in the background.
          readerEndKey = '';
          readerEndSince = 0;
        }
      } else {
        if (readerEndKey !== endKey || !readerEndSince) {
          readerEndKey = endKey;
          readerEndSince = ts;
        }
        currentReader.dwelled = ts - readerEndSince >= READER_END_DWELL_MS;
        if (!currentReader.dwelled && !readerDwellTimer) {
          const remaining = Math.max(50, READER_END_DWELL_MS - (ts - readerEndSince));
          readerDwellTimer = setTimeout(() => {
            readerDwellTimer = null;
            if (document.visibilityState === 'hidden') return;
            sendObserve(false);
          }, remaining);
        }
      }
    } else {
      readerEndKey = '';
      readerEndSince = 0;
      clearReaderDwellTimer();
      if (currentReader) currentReader.dwelled = false;
    }
    return currentReader;
  }

  function readerStateKey() {
    if (!currentReader || typeof currentReader !== 'object') return '';
    return [
      currentReader.available ? 1 : 0,
      currentReader.ready ? 1 : 0,
      currentReader.atEnd ? 1 : 0,
      currentReader.scrolled ? 1 : 0,
      currentReader.dwelled ? 1 : 0,
      currentReader.short ? 1 : 0,
      currentReader.container ? 1 : 0,
      currentReader.mode || '',
      currentReader.page || 0,
      currentReader.maxPage || 0,
    ].join(',');
  }

  function observeStateKey() {
    return [
      location.pathname + location.search,
      factsVersion,
      document.visibilityState || 'visible',
      readerStateKey(),
      (facts && facts.pageUnit && facts.pageUnit.number) || '',
      (facts && facts.series && facts.series.key) || '',
    ].join('|');
  }

  function sendAction(action, value) {
    const payload = {
      tab_id: tabId,
      seq: ++actionSeq,
      action,
      value: value === undefined ? null : value,
    };
    runtimeSend({ type: 'action', tabClientId: tabId, payload });
  }

  function sendObserve(force) {
    if (!adapterFor()) return;
    const now = Date.now();
    refreshReaderState(now);
    const stateKey = observeStateKey();
    const gap = now - lastObserveAt;
    const completion = isReaderComplete(currentReader);
    if (!force) {
      // A completion state change jump-starts the request even inside the
      // minimum gap, so reaching the end of a chapter cannot be throttled
      // away by a fast navigation.
      if (gap < OBSERVE_MIN_GAP_MS && !(completion && stateKey !== lastObserveState)) {
        if (!observeTimer) {
          observeTimer = setTimeout(() => {
            observeTimer = null;
            sendObserve(false);
          }, OBSERVE_MIN_GAP_MS - gap);
        }
        return;
      }
      // Idle pages only need a low-rate heartbeat; any fact, URL, reader-end
      // or visibility change sends immediately (subject to the minimum gap).
      if (stateKey === lastObserveState && gap < OBSERVE_IDLE_HEARTBEAT_MS) return;
    }
    if (observeTimer) {
      clearTimeout(observeTimer);
      observeTimer = null;
    }
    lastObserveAt = now;
    lastObserveState = stateKey;
    const payloadFacts = Object.assign({}, facts || {});
    if (currentReader !== null && currentReader !== undefined) payloadFacts.reader = currentReader;
    else delete payloadFacts.reader;
    // Reaching the end of a chapter while the tab is visible is a real read;
    // if the user switches away right as they reach the end, still report it
    // as a visible page observation so it is counted from the offline queue.
    const visibility = document.visibilityState === 'hidden' && completion && adapterFor() === 'weebcentral'
      ? 'visible'
      : (document.visibilityState || 'visible');
    const payload = {
      tab_id: tabId,
      seq: ++observeSeq,
      href: location.href,
      title: document.title,
      visibility,
      facts: payloadFacts,
    };
    runtimeSend({ type: 'observe', tabClientId: tabId, payload });
  }

  function scheduleObserve(ms, force) {
    if (!adapterFor()) return;
    if (force) {
      sendObserve(true);
      return;
    }
    const delay = Math.max(0, Number(ms) || 0);
    if (delay === 0) {
      sendObserve(false);
      return;
    }
    const due = Date.now() + delay;
    if (scheduledObserveTimer) {
      if (due >= scheduledObserveDue) return;
      clearTimeout(scheduledObserveTimer);
    }
    scheduledObserveDue = due;
    scheduledObserveTimer = setTimeout(() => {
      scheduledObserveTimer = null;
      scheduledObserveDue = 0;
      sendObserve(false);
    }, delay);
  }

  try {
    browser.runtime.onMessage.addListener((message) => {
      if (!message || (message.type !== 'atServerResponse' && message.type !== 'atVideoProgress')) return;
      if (message.type === 'atVideoProgress') {
        // Background notices when the player reaches the completion point;
        // send the observation immediately instead of waiting for heartbeat.
        if (adapterFor()) sendObserve(true);
        return;
      }
      if (message.tabClientId && message.tabClientId !== tabId) return;
      if (message.sourceHref) {
        try {
          const source = new URL(message.sourceHref);
          const now = new URL(location.href);
          if (source.host !== now.host || source.pathname !== now.pathname) return;
        } catch (e) {}
      }
      if (message.error) {
        renderOverlay({
          id: 'mobile-conn-error:' + message.error,
          tone: 'warn',
          title: 'Anime Tracker',
          body: message.error,
          actions: [{ id: 'dismiss', label: 'OK', primary: true }],
          autoHideMs: 6000,
        });
        return;
      }
      const response = message.response;
      if (!response) return;
      updateChipFromResponse(response);
      renderOverlay(response.overlay || null);
      if (response.navigate) {
        try {
          const target = new URL(response.navigate);
          if (/(^|\.)(weebcentral\.com|animepahe\.[a-z]+)$/i.test(target.hostname)) {
            setTimeout(() => { location.assign(target.href); }, 150);
          }
        } catch (e) {}
      }
    });
  } catch (e) {}

  // ------------------------------------------------------------ page facts
  let pageKey = '';
  let facts = {};
  let factsVersion = 0;
  let latestWeebSeries = null;
  let latestAnimeSeries = null;
  let cachedWeebChapter = null;
  let cachedAnimePlay = null;
  let autoLoadKey = '';
  const weebMetaResolved = new Map();
  const weebMetaPending = new Map();
  const weebMetaWatched = new Set();
  const animeMetaResolved = new Map();
  const animeMetaPending = new Map();
  const animeMetaWatched = new Set();

  function setFacts(next) {
    const obj = next || {};
    let json = '';
    try { json = JSON.stringify(obj); } catch (e) { json = ''; }
    let previous = '';
    try { previous = JSON.stringify(facts || {}); } catch (e) { previous = ''; }
    if (json && json === previous) return;
    facts = obj;
    factsVersion += 1;
  }

  async function fetchText(url, headers) {
    const res = await fetch(url, { credentials: 'include', headers: headers || {} });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    return await res.text();
  }

  function collectWeebSeriesUnitsFromDoc(root, base) {
    const out = [];
    const seen = new Set();
    for (const a of root.querySelectorAll('a[href*="/chapters/"]')) {
      let url;
      try { url = new URL(a.getAttribute('href'), base).href; } catch (e) { continue; }
      if (seen.has(url)) continue;
      const text = norm((a.textContent || '') + ' ' + (a.getAttribute('title') || ''));
      const m = text.match(/(?:^|\b)(?:chapter|episode|ch\.?)\s*#?\s*([0-9]+(?:\.[0-9]+)?)/i);
      if (!m) continue;
      const num = Number(m[1]);
      if (!Number.isFinite(num)) continue;
      seen.add(url);
      out.push({ url, number: num, label: 'Chapter ' + m[1] });
    }
    return out;
  }

  function weebMetaFromDoc(doc, base) {
    const meta = {};
    const cover = extractCoverImage(doc, base);
    if (cover) meta.cover = cover;
    const status = extractSiteStatus(doc, base);
    if (status) meta.status = status;
    return meta;
  }

  function loadWeebSeriesMeta(key, seriesUrl, pageDoc) {
    const base = location.origin;
    const pageInfo = pageDoc
      ? Promise.resolve(weebMetaFromDoc(pageDoc, base))
      : fetchText(seriesUrl)
          .then((html) => weebMetaFromDoc(new DOMParser().parseFromString(html, 'text/html'), base))
          .catch(() => ({}));
    const listInfo = fetchText(seriesUrl + '/full-chapter-list', { 'HX-Request': 'true' })
      .then((html) => {
        const doc = new DOMParser().parseFromString(html, 'text/html');
        const units = collectWeebSeriesUnitsFromDoc(doc, base);
        return { units, latestUnit: latestUnitNumber(units) };
      })
      .catch(() => ({ units: [], latestUnit: null }));
    const promise = Promise.all([pageInfo, listInfo]).then(([pageMeta, list]) => {
      const result = {
        meta: mergeSeriesMeta(pageMeta, { latestUnit: list.latestUnit }),
        units: list.units || [],
        latestUnit: list.latestUnit,
      };
      weebMetaResolved.set(key, result);
      weebMetaPending.delete(key);
      return result;
    });
    weebMetaPending.set(key, promise);
    return promise;
  }

  function refreshWeebcentral() {
    const path = location.pathname;
    const origin = location.origin;

    let m = path.match(/^\/chapters\/([A-Za-z0-9]+)/i);
    if (m) {
      pageKey = 'ch:' + m[1];
      let chapterInfo = cachedWeebChapter && cachedWeebChapter.pageKey === pageKey ? cachedWeebChapter : null;
      if (!chapterInfo) {
        const titleParts = String(document.title || '').split('|').map(norm).filter(Boolean);
        const unitPart = titleParts.find((p) => /(?:chapter|episode|ch\.)/i.test(p)) || '';
        const numMatch = unitPart.match(/([0-9]+(?:\.[0-9]+)?)/);
        let number = numMatch ? Number(numMatch[1]) : null;
        let label = number !== null ? 'Chapter ' + numMatch[1] : '';
        if (number === null) {
          const h1 = document.querySelector('h1');
          const text = norm((h1 ? h1.textContent : '') + ' ' + (document.body ? document.body.innerText.slice(0, 1200) : ''));
          const mm = text.match(/(?:chapter|episode|ch\.?)\s*#?\s*([0-9]+(?:\.[0-9]+)?)/i);
          if (mm) { number = Number(mm[1]); label = 'Chapter ' + mm[1]; }
        }
        let seriesKey = '';
        let seriesUrl = '';
        let seriesTitle = '';
        for (const a of document.querySelectorAll('a[href*="/series/"]')) {
          let u;
          try { u = new URL(a.getAttribute('href'), origin); } catch (e) { continue; }
          const sm = u.pathname.match(/^\/series\/([A-Za-z0-9]+)/i);
          if (!sm || sm[1].toLowerCase() === 'random') continue;
          seriesKey = sm[1];
          seriesUrl = origin + '/series/' + seriesKey;
          seriesTitle = cleanTitle(a.textContent || '', 'manga');
          break;
        }
        if (!seriesTitle) {
          seriesTitle = seriesTitleFromPageTitle(document.title, 'manga');
        }
        if (!seriesTitle) {
          seriesTitle = titleParts.filter((p) => !/weeb\s*central/i.test(p) && !/(?:chapter|episode|ch\.)/i.test(p))[0] || '';
          seriesTitle = cleanTitle(seriesTitle, 'manga', true);
        }
        chapterInfo = { pageKey, number, label, seriesKey, seriesUrl, seriesTitle };
        if (number !== null && seriesKey) cachedWeebChapter = chapterInfo;
      }
      const { number, label, seriesKey, seriesUrl, seriesTitle } = chapterInfo;
      if (number !== null && seriesKey) {
        const unitPageKey = pageKey;
        const cachedMeta = weebMetaResolved.get(seriesKey);
        setFacts({
          pageUnit: {
            number,
            label: label || ('Chapter ' + number),
            seriesKey,
            seriesUrl,
            seriesTitle,
          },
          seriesMeta: cachedMeta ? cachedMeta.meta : {},
        });
        if (!cachedMeta) {
          let pending = weebMetaPending.get(seriesKey);
          if (!pending) pending = loadWeebSeriesMeta(seriesKey, seriesUrl, null);
          if (!weebMetaWatched.has(unitPageKey)) {
            weebMetaWatched.add(unitPageKey);
            pending.then((info) => {
              if (pageKey !== unitPageKey) return;
              if (!facts || !facts.pageUnit) return;
              if (String(facts.pageUnit.seriesKey || '').toLowerCase() !== seriesKey.toLowerCase()) return;
              setFacts(Object.assign({}, facts, { seriesMeta: info.meta || {} }));
              sendObserve(true);
            }).catch(() => {});
          }
        }
      } else if (facts && facts.pageUnit) {
        setFacts({});
      }
      return;
    }

    m = path.match(/^\/series\/([A-Za-z0-9]+)/i);
    if (m) {
      const key = 'series:' + m[1];
      const h1 = document.querySelector('h1');
      let title = h1 ? cleanTitle(h1.textContent || '', 'manga') : '';
      if (!title) title = seriesTitleFromPageTitle(document.title, 'manga');
      const seriesUrl = origin + '/series/' + m[1];
      const series = { key: m[1], url: seriesUrl, title };
      latestWeebSeries = series;
      if (key !== pageKey) {
        pageKey = key;
        const localMeta = weebMetaFromDoc(document, origin);
        const cached = weebMetaResolved.get(m[1]);
        if (cached && Array.isArray(cached.units) && cached.units.length) {
          setFacts({
            series,
            seriesMeta: mergeSeriesMeta(localMeta, cached.meta),
            unitsBusy: false,
            units: cached.units,
          });
          return;
        }
        setFacts({
          series,
          seriesMeta: mergeSeriesMeta(localMeta, cached && cached.meta),
          unitsBusy: true,
          units: [],
        });
        let pending = weebMetaPending.get(m[1]);
        if (!pending) pending = loadWeebSeriesMeta(m[1], seriesUrl, document);
        pending.then((info) => {
          if (pageKey !== key) return;
          let units = info.units || [];
          if (!units.length) units = collectWeebSeriesUnitsFromDoc(document, origin);
          const current = (latestWeebSeries && latestWeebSeries.key === m[1]) ? latestWeebSeries : series;
          const meta = mergeSeriesMeta(weebMetaFromDoc(document, origin), info.meta, { latestUnit: info.latestUnit });
          setFacts({ series: current, seriesMeta: meta, unitsBusy: false, units });
          sendObserve(true);
        }).catch(() => {
          if (pageKey !== key) return;
          const units = collectWeebSeriesUnitsFromDoc(document, origin);
          const current = (latestWeebSeries && latestWeebSeries.key === m[1]) ? latestWeebSeries : series;
          setFacts({ series: current, seriesMeta: localMeta, unitsBusy: false, units });
          sendObserve(true);
        });
      } else if (facts.series && facts.series.key === m[1]) {
        if (title && facts.series.title !== title) {
          setFacts(Object.assign({}, facts, { series }));
        }
      }
      return;
    }

    if (pageKey !== 'weeb:other') {
      pageKey = 'weeb:other';
      setFacts({});
    }
  }

  // ------------------------------------------------------------ animepahe
  const anf = (url) => fetch(url, {
    credentials: 'include',
    headers: {
      'Accept': 'application/json, text/javascript, */*; q=0.01',
      'X-Requested-With': 'XMLHttpRequest',
    },
  });

  async function fetchAnimePage(key, page, tries) {
    const attempts = Math.max(1, Number(tries) || 2);
    let lastErr = null;
    for (let attempt = 0; attempt < attempts; attempt++) {
      try {
        const res = await anf(
          location.origin + '/api?m=release&id=' + encodeURIComponent(key) + '&sort=episode_asc&page=' + page,
        );
        if (res.status === 403 || res.status === 408 || res.status === 425 || res.status === 429 || res.status >= 500) {
          lastErr = new Error('HTTP ' + res.status);
          const retryAfter = Number(res.headers.get('retry-after') || 0);
          if (attempt + 1 < attempts) {
            await sleep(Math.max(1200 * Math.pow(1.8, attempt), Math.min(8000, retryAfter * 1000)));
          }
          continue;
        }
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const ct = String(res.headers.get('content-type') || '');
        if (ct.indexOf('json') === -1) throw new Error('Non-JSON response (site check?)');
        return await res.json();
      } catch (e) {
        lastErr = e;
        if (attempt + 1 >= attempts) break;
        await sleep(900 * (attempt + 1));
      }
    }
    throw lastErr || new Error('Episode list request failed');
  }

  function animeUnitsFromPage(data, key) {
    const items = Array.isArray(data) ? data : (Array.isArray(data.data) ? data.data : (Array.isArray(data.results) ? data.results : []));
    const units = [];
    for (const item of items) {
      const session = item.session || item.episode_session || item.slug;
      const ep = Number(item.episode);
      if (!session || !Number.isFinite(ep)) continue;
      units.push({
        url: location.origin + '/play/' + key + '/' + session,
        number: ep,
        label: 'Episode ' + ep,
      });
    }
    return { units, lastPage: Number(data && data.last_page) || 1, empty: !items.length };
  }

  function animeMetaFromDoc(doc, base) {
    const meta = {};
    const cover = extractCoverImage(doc, base);
    if (cover) meta.cover = cover;
    const status = extractSiteStatus(doc, base);
    if (status) meta.status = status;
    return meta;
  }

  async function fetchAnimeLatestEpisode(key) {
    try {
      const first = await fetchAnimePage(key, 1, 1);
      const firstParsed = animeUnitsFromPage(first, key);
      let latest = latestUnitNumber(firstParsed.units) || 0;
      const lastPage = Math.max(1, Number(first && first.last_page) || 1);
      if (lastPage > 1) {
        const last = await fetchAnimePage(key, lastPage, 1);
        const lastParsed = animeUnitsFromPage(last, key);
        const lastLatest = latestUnitNumber(lastParsed.units) || 0;
        if (lastLatest > latest) latest = lastLatest;
      }
      return latest || null;
    } catch (e) {
      return null;
    }
  }

  function loadAnimeSeriesMeta(key, seriesUrl, pageDoc) {
    const base = location.origin;
    const pageInfo = pageDoc
      ? Promise.resolve(animeMetaFromDoc(pageDoc, base))
      : fetchText(seriesUrl)
          .then((html) => animeMetaFromDoc(new DOMParser().parseFromString(html, 'text/html'), base))
          .catch(() => ({}));
    const latestInfo = pageDoc
      ? Promise.resolve(null)
      : fetchAnimeLatestEpisode(key);
    const promise = Promise.all([pageInfo, latestInfo]).then(([pageMeta, latestUnit]) => {
      const result = { meta: mergeSeriesMeta(pageMeta, { latestUnit }) };
      animeMetaResolved.set(key, result);
      animeMetaPending.delete(key);
      return result;
    });
    animeMetaPending.set(key, promise);
    return promise;
  }

  async function fetchAnimeUnitsAll(key) {
    const first = animeUnitsFromPage(await fetchAnimePage(key, 1, 2), key);
    const units = [...first.units];
    const lastPage = Math.max(1, Number(first.lastPage) || 1);
    const maxPage = Math.min(lastPage, 12);
    for (let page = 2; page <= maxPage; page++) {
      await sleep(220);
      try {
        const parsed = animeUnitsFromPage(await fetchAnimePage(key, page, 1), key);
        units.push(...parsed.units);
        if (parsed.empty) break;
      } catch (e) {
        break;
      }
    }
    return units;
  }

  async function fetchAnimeUnitsFind(key, suffix) {
    let page = 1;
    const maxPage = 30;
    while (page <= maxPage) {
      if (page > 1) await sleep(260);
      const parsed = animeUnitsFromPage(await fetchAnimePage(key, page, 2), key);
      const found = parsed.units.find((u) => u.url.toLowerCase().endsWith(suffix));
      if (found) return found;
      if (parsed.empty || page >= parsed.lastPage) break;
      page += 1;
    }
    return null;
  }

  function refreshAnimepahe() {
    const path = location.pathname;
    const origin = location.origin;

    let pm = path.match(/^\/play\/([0-9a-fA-F-]+)\/([A-Za-z0-9]+)/i);
    if (pm) {
      const key = 'play:' + pm[1] + ':' + pm[2];
      const first = key !== pageKey;
      pageKey = key;
      let playInfo = cachedAnimePlay && cachedAnimePlay.key === key ? cachedAnimePlay : null;
      if (!playInfo) {
        let seriesTitle = seriesTitleFromPageTitle(document.title, 'anime');
        if (!seriesTitle) {
          const h1 = document.querySelector('h1, .anime-title, .title');
          if (h1) seriesTitle = cleanTitle(h1.textContent, 'anime');
        }
        let number = null;
        let label = '';
        const titleText = String(document.title || '');
        const titleMatch = titleText.match(/(?:episode|ep\.?)\s*([0-9]+(?:\.[0-9]+)?)/i);
        if (titleMatch) {
          number = Number(titleMatch[1]);
          label = 'Episode ' + titleMatch[1];
        } else {
          const h1 = document.querySelector('h1');
          const bodyText = norm((h1 ? h1.textContent : '') + ' ' + (document.body ? document.body.innerText.slice(0, 1500) : ''));
          const mm = bodyText.match(/(?:episode|ep\.?)\s*([0-9]+(?:\.[0-9]+)?)/i);
          if (mm) { number = Number(mm[1]); label = 'Episode ' + mm[1]; }
        }
        playInfo = { key, seriesTitle, number, label };
        if (number !== null) cachedAnimePlay = playInfo;
      }
      const { seriesTitle, number, label } = playInfo;
      const seriesUrl = origin + '/anime/' + pm[1];
      const cachedMeta = animeMetaResolved.get(pm[1]);
      const build = (num, lbl) => {
        const metaEntry = animeMetaResolved.get(pm[1]);
        return {
          pageUnit: { number: num, label: lbl, seriesKey: pm[1], seriesUrl, seriesTitle },
          seriesMeta: metaEntry ? metaEntry.meta : {},
        };
      };
      if (number !== null) setFacts(build(number, label));
      if (!cachedMeta) {
        let pendingMeta = animeMetaPending.get(pm[1]);
        if (!pendingMeta) pendingMeta = loadAnimeSeriesMeta(pm[1], seriesUrl, null);
        if (!animeMetaWatched.has(key)) {
          animeMetaWatched.add(key);
          pendingMeta.then((info) => {
            if (pageKey !== key) return;
            if (!facts || !facts.pageUnit) return;
            setFacts(Object.assign({}, facts, { seriesMeta: info.meta || {} }));
            sendObserve(true);
          }).catch(() => {});
        }
      }
      // Press the site's "Click to load" tile so the real player starts.
      const loader = document.querySelector('.click-to-load');
      if (loader && loader.getAttribute('data-url')) {
        const loaderKey = key + '|' + loader.getAttribute('data-url');
        if (autoLoadKey !== loaderKey) {
          autoLoadKey = loaderKey;
          setTimeout(() => {
            try {
              if (pageKey === key && document.querySelector('.click-to-load') === loader) loader.click();
            } catch (e) {}
          }, 700);
        }
      }
      if (first) {
        fetchAnimeUnitsFind(pm[1], '/' + pm[2].toLowerCase())
          .then((found) => {
            if (pageKey !== key || !found) return;
            if (number === null || (facts.pageUnit || {}).number !== found.number) {
              setFacts(build(found.number, found.label));
              scheduleObserve(0, true);
            }
          })
          .catch(() => {});
      }
      return;
    }

    const sm = path.match(/^\/anime\/([0-9a-fA-F-]+)/i);
    if (sm) {
      const key = 'anime:' + sm[1];
      const first = key !== pageKey;
      pageKey = key;
      const h1 = document.querySelector('h1');
      let seriesTitle = h1 ? cleanTitle(h1.textContent || '', 'anime') : '';
      if (!seriesTitle) seriesTitle = seriesTitleFromPageTitle(document.title, 'anime');
      const seriesUrl = origin + '/anime/' + sm[1];
      const series = { key: sm[1], url: seriesUrl, title: seriesTitle };
      latestAnimeSeries = series;
      if (first) {
        setFacts({ series, seriesMeta: animeMetaFromDoc(document, origin), unitsBusy: true, units: [] });
        const scrapeDomUnits = () => {
          const units = [];
          const seen = new Set();
          for (const a of document.querySelectorAll('a[href*="/play/"]')) {
            let u;
            try { u = new URL(a.getAttribute('href'), origin); } catch (e) { continue; }
            const em = u.pathname.match(/^\/play\/[0-9a-fA-F-]+\/([A-Za-z0-9]+)/i);
            if (!em || seen.has(u.href)) continue;
            const txt = norm(a.textContent || '');
            const nm = txt.match(/([0-9]+(?:\.[0-9]+)?)/);
            const num = nm ? Number(nm[1]) : null;
            if (num === null) continue;
            seen.add(u.href);
            units.push({ url: u.href, number: num, label: 'Episode ' + num });
          }
          return units;
        };
        let unitsDone = false;
        const currentSeries = () => ((latestAnimeSeries && latestAnimeSeries.key === sm[1]) ? latestAnimeSeries : series);
        const finishUnits = (units) => {
          if (pageKey !== key || unitsDone) return;
          unitsDone = true;
          const meta = mergeSeriesMeta(
            animeMetaFromDoc(document, origin),
            { latestUnit: latestUnitNumber(units) },
          );
          const previous = animeMetaResolved.get(sm[1]);
          animeMetaResolved.set(sm[1], {
            meta: mergeSeriesMeta(meta, previous && previous.meta),
          });
          setFacts({ series: currentSeries(), seriesMeta: meta, unitsBusy: false, units });
          sendObserve(true);
        };
        const loadUnits = async () => {
          for (let round = 0; round < 4 && pageKey === key && !unitsDone; round++) {
            if (round > 0) await sleep(round === 1 ? 900 : (round === 2 ? 1800 : 3000));
            if (pageKey !== key || unitsDone) return;
            try {
              const units = await fetchAnimeUnitsAll(sm[1]);
              if (units.length) { finishUnits(units); return; }
            } catch (e) {}
            if (pageKey !== key || unitsDone) return;
            const domUnits = scrapeDomUnits();
            if (domUnits.length) { finishUnits(domUnits); return; }
          }
          if (pageKey !== key || unitsDone) return;
          finishUnits([]);
          // Keep watching briefly for the list to appear.
          let late = 0;
          const latePoll = () => {
            if (pageKey !== key || late >= 12) return;
            setTimeout(() => {
              if (pageKey !== key) return;
              late += 1;
              const domUnits = scrapeDomUnits();
              if (domUnits.length && facts.units && !facts.units.length) {
                const meta = mergeSeriesMeta(
                  animeMetaFromDoc(document, origin),
                  { latestUnit: latestUnitNumber(domUnits) },
                );
                setFacts({ series: currentSeries(), seriesMeta: meta, unitsBusy: false, units: domUnits });
                sendObserve(true);
                return;
              }
              if (facts.units && facts.units.length) return;
              fetchAnimeUnitsAll(sm[1])
                .then((units) => {
                  if (pageKey !== key) return;
                  if (units.length) {
                    const meta = mergeSeriesMeta(
                      animeMetaFromDoc(document, origin),
                      { latestUnit: latestUnitNumber(units) },
                    );
                    setFacts({ series: currentSeries(), seriesMeta: meta, unitsBusy: false, units });
                    sendObserve(true);
                  } else latePoll();
                })
                .catch(() => latePoll());
            }, 5000);
          };
          latePoll();
        };
        loadUnits();
      } else if (facts.series && facts.series.key === sm[1]) {
        if (seriesTitle && facts.series.title !== seriesTitle) {
          setFacts(Object.assign({}, facts, { series }));
        }
      }
      return;
    }

    if (pageKey !== 'anime:other') {
      pageKey = 'anime:other';
      setFacts({});
    }
  }

  // ------------------------------------------------------------ reader / ads
  function detectChallenge() {
    try {
      const t = String(document.title || '').toLowerCase();
      if (t === 'just a moment...' || t === 'just a moment' || t.indexOf('attention required') !== -1) return true;
      if (document.querySelector('#challenge-running, #cf-challenge-running, #challenge-stage, .cf-browser-verification')) return true;
    } catch (e) {}
    return false;
  }

  const AD_OVERLAY_RE = /(over\s*18|confirm\s+that\s+you.{0,40}(?:allow|18)|click\s+["'\u201c\u201d]?allow|allow\s+(?:notifications?|to\s+(?:view|continue|watch))|enable\s+notifications|show\s+notifications|verify\s+you\s+are\s+(?:human|18|over)|prove\s+you.{0,30}(?:human|robot)|not\s+a\s+robot|age\s+verification|turn\s+on\s+notifications|press\s+allow)/i;

  function cleanAdOverlays() {
    try {
      if (/(^|\.)cloudflare\.com$/i.test(location.hostname || '')) return;
      if (detectChallenge()) return;
      const root = document.body;
      if (!root) return;
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
      let node;
      let guard = 0;
      while ((node = walker.nextNode()) && guard++ < 4000) {
        const text = norm(node.nodeValue || '');
        if (!text || text.length > 240 || !AD_OVERLAY_RE.test(text)) continue;
        let el = node.parentElement;
        if (!el) continue;
        if (el.closest && el.closest('#anime-tracker-overlay-host, #anime-tracker-chip-host')) continue;
        for (let i = 0; i < 8 && el && el !== document.body && el !== document.documentElement; i++, el = el.parentElement) {
          let st;
          try { st = getComputedStyle(el); } catch (e) { break; }
          const z = parseInt(st.zIndex || '0', 10) || 0;
          const r = el.getBoundingClientRect();
          const fixed = st.position === 'fixed';
          const floating = fixed || (st.position === 'absolute' && z >= 100) || z >= 1000;
          if (floating && r.width >= 120 && r.height >= 60 && !el.querySelector('video')) {
            try { el.style.setProperty('display', 'none', 'important'); } catch (e) { try { el.remove(); } catch (e2) {} }
            return;
          }
        }
      }
    } catch (e) {}
  }

  let readerEndHref = '';
  let readerScroller = null;

  function findScrollParent(el) {
    let node = el ? el.parentElement : null;
    while (node && node !== document.body && node !== document.documentElement) {
      try {
        const st = getComputedStyle(node);
        if (/(auto|scroll|overlay)/i.test(st.overflowY || '') && node.scrollHeight > node.clientHeight + 40) {
          return node;
        }
      } catch (e) {}
      node = node.parentElement;
    }
    return null;
  }

  function collectReader() {
    const docEl = document.documentElement;
    if (!docEl) return null;
    const vh = window.innerHeight || docEl.clientHeight || 0;
    if (vh <= 0) return { available: true, ready: false, atEnd: false, scrolled: false, short: false, progress: 0, mode: 'strip' };
    const selectors = ['#chapter-images', '.chapter-images', '.reader-content', '#readerarea', '#reader', '.reading-content', '.chapter-content', '.entry-content', 'main article'];
    let el = null;
    for (const sel of selectors) {
      let cand = null;
      try { cand = document.querySelector(sel); } catch (e) { cand = null; }
      if (!cand) continue;
      const r = cand.getBoundingClientRect();
      if (r.height >= Math.max(120, vh * 0.12)) { el = cand; break; }
    }
    if (!el) el = document.body || docEl;
    let imgs = [];
    try { imgs = Array.from(el.querySelectorAll('img')); } catch (e) { imgs = []; }
    const textLen = String((el.innerText || el.textContent || '')).trim().length;
    const pageReady = document.readyState === 'interactive' || document.readyState === 'complete';

    // Paged readers (one page/spread at a time).
    let maxInput = null;
    try { maxInput = document.getElementById('max_page') || el.querySelector('#max_page'); } catch (e) { maxInput = null; }
    const parsedMax = maxInput ? parseInt(maxInput.value, 10) : NaN;
    let pagedMax = Number.isFinite(parsedMax) && parsedMax > 0 ? parsedMax : 0;
    let pagedCurrent = 0;
    let pagedMarkers = false;
    let maxSeen = 0;
    const visiblePages = new Set();
    try {
      for (const node of Array.from(el.querySelectorAll('[x-show]'))) {
        const attr = String(node.getAttribute('x-show') || '');
        const m = attr.match(/\bpage\s*===?\s*(\d+)/);
        if (!m) continue;
        pagedMarkers = true;
        const n = parseInt(m[1], 10);
        if (n > maxSeen) maxSeen = n;
        if (node.getClientRects().length > 0 && n > 0) visiblePages.add(n);
      }
    } catch (e) {}
    if (!pagedMax && maxSeen > 0) pagedMax = maxSeen;
    try {
      const root = (el.closest && el.closest('[x-data]')) || document.querySelector('[x-data="singlePageNavigation"]');
      if (root && typeof Alpine !== 'undefined' && Alpine && typeof Alpine.$data === 'function') {
        const data = Alpine.$data(root);
        if (data) {
          const p = parseInt(data.page, 10);
          const m = parseInt(data.max_page, 10);
          if (Number.isFinite(p) && p > 0) pagedCurrent = p;
          if (Number.isFinite(m) && m > 0) pagedMax = m;
        }
      }
    } catch (e) {}
    if (!pagedCurrent && visiblePages.size === 1) pagedCurrent = Array.from(visiblePages)[0];
    const paged = Boolean(pagedMarkers || (Number.isFinite(parsedMax) && parsedMax > 0));
    if (paged) {
      if (!pagedMax || !pagedCurrent) {
        return { available: true, ready: false, atEnd: false, scrolled: false, short: false, progress: 0, mode: 'paged', page: pagedCurrent, maxPage: pagedMax };
      }
      const visibleImgs = imgs.filter((img) => {
        try { return img.getClientRects().length > 0; } catch (e) { return false; }
      });
      const imagesReady = visibleImgs.length > 0 && visibleImgs.every((img) => img.complete);
      const ready = pageReady && imagesReady;
      const atEnd = ready && pagedCurrent >= pagedMax;
      const scrolled = pagedCurrent > 1;
      return {
        available: true,
        ready,
        atEnd,
        scrolled,
        short: pagedMax <= 1,
        progress: Number(Math.max(0, Math.min(1, pagedCurrent / pagedMax)).toFixed(3)),
        mode: 'paged',
        page: pagedCurrent,
        maxPage: pagedMax,
      };
    }

    // Strip/scroll reader.  Mobile browsers may put the reader inside an
    // inner scroll container, so check that first and fall back to viewport.
    const pageReadyEnough = pageReady && (imgs.length > 0 || textLen > 250);
    if (!pageReadyEnough) return { available: true, ready: false, atEnd: false, scrolled: false, short: false, progress: 0, mode: 'strip' };
    const lastImg = imgs.length ? imgs[imgs.length - 1] : null;
    const imagesReady = !lastImg || lastImg.complete;
    const margin = Math.max(48, Math.min(180, vh * 0.15));

    const scrollParent = findScrollParent(el);
    let viewTop = 0;
    let viewHeight = vh;
    let scrollTop = window.scrollY || window.pageYOffset || 0;
    let scrolledContainer = false;
    if (scrollParent) {
      const pr = scrollParent.getBoundingClientRect();
      const er = el.getBoundingClientRect();
      const contentStart = er.top - pr.top + scrollParent.scrollTop;
      const contentEnd = contentStart + er.height;
      viewTop = contentStart;
      viewHeight = scrollParent.clientHeight;
      scrollTop = scrollParent.scrollTop;
      const scrollable = contentEnd - contentStart > viewHeight * 1.08;
      const reachedEnd = !scrollable || scrollTop + viewHeight >= contentEnd - margin;
      if (scrollable && reachedEnd && imagesReady) readerEndHref = location.href;
      const atEnd = Boolean(reachedEnd && imagesReady && (scrollable ? readerEndHref === location.href : true));
      const scrolled = scrollTop > 24;
      const span = Math.max(1, contentEnd - viewHeight);
      const progress = !scrollable ? 1 : Math.max(0, Math.min(1, scrollTop / span));
      if (scrollable) scrolledContainer = true;
      if (scrolledContainer) {
        return {
          available: true,
          ready: true,
          atEnd,
          scrolled,
          short: !scrollable,
          progress: Number(progress.toFixed(3)),
          mode: 'strip',
          container: true,
        };
      }
    }

    const rect = el.getBoundingClientRect();
    const top = rect.top + scrollTop;
    const bottom = rect.bottom + scrollTop;
    const contentHeight = Math.max(0, bottom - top);
    const scrollable = contentHeight > vh * 1.08;
    const reachedEnd = !scrollable || (scrollTop + vh >= bottom - margin);
    if (scrollable && reachedEnd && imagesReady) readerEndHref = location.href;
    const atEnd = Boolean(reachedEnd && imagesReady && (scrollable ? readerEndHref === location.href : true));
    const scrolled = scrollTop > 24;
    const span = Math.max(1, bottom - vh);
    const progress = !scrollable ? 1 : Math.max(0, Math.min(1, scrollTop / span));
    return {
      available: true,
      ready: true,
      atEnd,
      scrolled,
      short: !scrollable,
      progress: Number(progress.toFixed(3)),
      mode: 'strip',
      contentHeight: Math.round(contentHeight),
      scrollY: Math.round(scrollTop),
    };
  }

  function adapterFor() {
    const host = location.hostname.toLowerCase();
    if (/(^|\.)weebcentral\.com$/.test(host)) return 'weebcentral';
    if (/(^|\.)animepahe\.[a-z]+$/.test(host)) return 'animepahe';
    return '';
  }

  let lastCleanAt = 0;
  let tickTimer = null;
  let adScanDirty = true;

  function watchAdOverlayMutations() {
    try {
      if (typeof MutationObserver === 'undefined' || !document.documentElement) return;
      const observer = new MutationObserver((mutations) => {
        if (adScanDirty) return;
        for (const mutation of mutations) {
          const target = mutation.target;
          const element = target && target.nodeType === 1 ? target : target && target.parentElement;
          if (element && element.closest && element.closest('#anime-tracker-overlay-host, #anime-tracker-chip-host')) continue;
          adScanDirty = true;
          return;
        }
      });
      observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true });
    } catch (e) {}
  }

  function tick() {
    try {
      if (document.visibilityState === 'hidden') return;
      const now = Date.now();
      if (now - lastCleanAt > 1400 && (adScanDirty || now - lastCleanAt > 5000)) {
        lastCleanAt = now;
        adScanDirty = false;
        cleanAdOverlays();
      }
      const adapter = adapterFor();
      if (adapter === 'weebcentral') refreshWeebcentral();
      else if (adapter === 'animepahe') refreshAnimepahe();
      else if (pageKey !== 'other') { pageKey = 'other'; setFacts({}); }
      const hrefKey = location.pathname + location.search;
      if (hrefKey !== currentHrefKey) {
        currentHrefKey = hrefKey;
        chipOpen = false;
        latestResponse = null;
        renderChip();
        renderOverlay(null);
      }
      if (detectChallenge() && !(facts && facts.challenge)) {
        facts = Object.assign({}, facts, { challenge: true });
        factsVersion += 1;
      }
      if (adapter) {
        refreshReaderState(now);
        sendObserve(false);
      }
    } catch (e) {}
  }

  function startTicking(delay) {
    if (tickTimer) {
      clearTimeout(tickTimer);
      tickTimer = null;
    }
    if (document.visibilityState === 'hidden') return;
    tickTimer = setTimeout(() => {
      tickTimer = null;
      tick();
      if (document.visibilityState !== 'hidden') startTicking(1500);
    }, Math.max(0, Number(delay) || 0));
  }

  tick();
  try {
    watchAdOverlayMutations();
    document.addEventListener('DOMContentLoaded', () => { tick(); startTicking(200); });
    window.addEventListener('load', () => tick());
    window.addEventListener('scroll', () => scheduleObserve(160, false), { passive: true, capture: true });
    window.addEventListener('resize', () => scheduleObserve(300, false));
    window.addEventListener('click', () => scheduleObserve(500, false), true);
    window.addEventListener('keydown', () => scheduleObserve(500, false), true);
    const flushPendingObserve = () => {
      try {
        if (observeTimer) {
          clearTimeout(observeTimer);
          observeTimer = null;
        }
        if (document.visibilityState === 'hidden' && tickTimer) {
          clearTimeout(tickTimer);
          tickTimer = null;
        }
        sendObserve(true);
      } catch (e) {}
    };
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden') {
        // Capture the state synchronously before the browser freezes this
        // page; otherwise an end-of-chapter reached between ticks is lost.
        flushPendingObserve();
        return;
      }
      tick();
      startTicking(1500);
      scheduleObserve(100, false);
    });
    window.addEventListener('pagehide', flushPendingObserve);
    window.addEventListener('beforeunload', flushPendingObserve);
    startTicking(250);
    setTimeout(tick, 700);
  } catch (e) {}
})();
