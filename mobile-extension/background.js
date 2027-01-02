/* Anime Tracker mobile extension background page.
 *
 * Owns the paired server URL, per-device token, offline event queue and all
 * network traffic.  Content scripts never receive the token; they only send
 * observations/actions here and receive the backend's overlay directives.
 */

const STORAGE_DEFAULTS = {
  serverUrl: '',
  token: '',
  deviceId: '',
  deviceName: '',
  queue: [],
  epochs: {},
  lastError: '',
  pairedAt: '',
};

const VIDEO_FRESH_MS = 6000;
const MAX_QUEUE = 180;
const SUPPORTED_SITE_RE = /https?:\/\/(?:[^/]+\.)?(?:weebcentral\.com|animepahe\.[a-z]+)(?::\d+)?\//i;

let state = { ...STORAGE_DEFAULTS };
let loaded = false;
let sending = false;
let retryTimer = null;
let retryDelayMs = 2000;
let tabVideos = new Map(); // browser tab id -> Map(frameId -> {href, videos, at, startedAt, pageKey})
let tabUrls = new Map();
let tabNavAt = new Map(); // browser tab id -> wall-clock time of the latest top-level navigation
let tabContentPage = new Map(); // browser tab id -> path+search last observed by the top content script
let updateCheckResult = null;
let updateCheckedAt = 0;
const UPDATE_CHECK_INTERVAL_MS = 60 * 60 * 1000;

function loadState() {
  if (loaded) return Promise.resolve();
  return browser.storage.local.get(STORAGE_DEFAULTS).then((stored) => {
    state = { ...STORAGE_DEFAULTS, ...(stored || {}) };
    if (!Array.isArray(state.queue)) state.queue = [];
    if (!state.epochs || typeof state.epochs !== 'object') state.epochs = {};
    loaded = true;
  });
}

function persistState(keys) {
  const payload = {};
  const wanted = keys || Object.keys(STORAGE_DEFAULTS);
  for (const key of wanted) payload[key] = state[key];
  return browser.storage.local.set(payload).catch(() => {});
}

let queuePersistTimer = null;
function persistQueueSoon() {
  if (queuePersistTimer) return;
  queuePersistTimer = setTimeout(() => {
    queuePersistTimer = null;
    persistState(['queue']);
  }, 150);
}

function newEventId() {
  try {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  } catch (e) {}
  return 'e' + Date.now().toString(36) + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
}

function cleanServerUrl(raw) {
  let text = String(raw || '').trim();
  if (!text) return '';
  if (!/^https?:\/\//i.test(text)) text = 'http://' + text;
  return text.replace(/\/+$/, '');
}

function friendlyError(data, fallback) {
  if (!data) return fallback;
  const detail = data.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') {
    if (typeof detail.message === 'string') return detail.message;
    if (typeof detail.error === 'string') return detail.error;
  }
  if (typeof data.error === 'string') return data.error;
  return fallback;
}

async function apiRequest(path, options) {
  const opts = options || {};
  const base = cleanServerUrl(state.serverUrl);
  if (!base) throw new Error('Enter the desktop server URL first.');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), Number(opts.timeoutMs) || 12000);
  try {
    const headers = { 'Accept': 'application/json' };
    if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
    if (opts.auth) {
      if (!state.token) throw new Error('This extension is not paired yet.');
      headers['Authorization'] = 'Bearer ' + state.token;
    }
    const res = await fetch(base + path, {
      method: opts.method || 'GET',
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: controller.signal,
      cache: 'no-store',
    });
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      const err = new Error(friendlyError(data, 'Server returned HTTP ' + res.status));
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data || {};
  } catch (e) {
    if (e && e.name === 'AbortError') {
      const timeoutErr = new Error('The desktop app did not respond in time.');
      timeoutErr.retryable = true;
      throw timeoutErr;
    }
    if (e && typeof e.status !== 'number') e.retryable = true;
    throw e;
  } finally {
    clearTimeout(timeout);
  }
}

function currentEpochsPayload() {
  return { ...(state.epochs || {}) };
}

function mergeEpochs(response) {
  let changed = false;
  if (response && response.epochs && typeof response.epochs === 'object') {
    for (const [id, value] of Object.entries(response.epochs)) {
      const n = Number(value);
      if (Number.isFinite(n) && n >= 0 && state.epochs[id] !== n) {
        state.epochs[id] = n;
        changed = true;
      }
    }
  }
  if (response && response.entry_id != null && response.entry_epoch != null) {
    const id = String(response.entry_id);
    const n = Number(response.entry_epoch);
    if (Number.isFinite(n) && n >= 0 && state.epochs[id] !== n) {
      state.epochs[id] = n;
      changed = true;
    }
  }
  if (changed) persistState(['epochs']);
}

function pageKeyFor(url) {
  try {
    const parsed = new URL(String(url || ''));
    return parsed.origin + parsed.pathname + parsed.search;
  } catch (e) {
    return String(url || '').split('#')[0];
  }
}

function pruneVideosForPage(tabId, pageKey) {
  const frames = tabVideos.get(tabId);
  if (!frames) return;
  for (const [frameId, entry] of frames.entries()) {
    if (!entry || !entry.pageKey || entry.pageKey !== pageKey) frames.delete(frameId);
  }
}

function attachVideos(tabId, expectedHref) {
  const frames = tabVideos.get(tabId);
  if (!frames) return [];
  const now = Date.now();
  const navAt = Number(tabNavAt.get(tabId)) || 0;
  const expectedKey = expectedHref ? pageKeyFor(expectedHref) : '';
  const snapshots = [];
  for (const [frameId, entry] of frames.entries()) {
    if (!entry || now - entry.at > VIDEO_FRESH_MS) {
      frames.delete(frameId);
      continue;
    }
    // Never let a video report from an older document or another page mark
    // the freshly opened episode as watched before its own video loads.
    if (navAt && Number(entry.startedAt) && Number(entry.startedAt) < navAt) {
      frames.delete(frameId);
      continue;
    }
    if (expectedKey && entry.pageKey && entry.pageKey !== expectedKey) continue;
    if (!entry.videos || !entry.videos.length) continue;
    snapshots.push({ frameId: String(frameId), href: entry.href || '', videos: entry.videos });
  }
  return snapshots.slice(0, 8);
}

function observationFacts(payload) {
  return payload && payload.facts && typeof payload.facts === 'object' ? payload.facts : {};
}

function observationSeriesKey(payload) {
  const facts = observationFacts(payload);
  const unit = facts.pageUnit && typeof facts.pageUnit === 'object' ? facts.pageUnit : {};
  const series = facts.series && typeof facts.series === 'object' ? facts.series : {};
  let site = '';
  try {
    const host = new URL(String((payload && payload.href) || '')).hostname.toLowerCase();
    if (/(^|\.)weebcentral\.com$/.test(host)) site = 'weeb';
    else if (/(^|\.)animepahe\.[a-z]+$/.test(host)) site = 'anime';
  } catch (e) {}
  const raw = String(
    unit.seriesKey || series.key || unit.seriesUrl || series.url || ''
  ).trim().toLowerCase();
  if (!site || !raw) return '';
  return site + ':' + raw;
}

function observationUnitNumber(payload) {
  const unit = observationFacts(payload).pageUnit;
  if (!unit || typeof unit !== 'object') return NaN;
  const number = Number(unit.number);
  if (Number.isFinite(number)) return number;
  const match = String(unit.label || unit.title || '').match(/([0-9]+(?:\.[0-9]+)?)/);
  return match ? Number(match[1]) : NaN;
}

function isObservationCompletion(item) {
  const payload = item && item.payload ? item.payload : {};
  const reader = observationFacts(payload).reader;
  if (
    reader &&
    typeof reader === 'object' &&
    reader.available &&
    reader.ready &&
    reader.atEnd &&
    (reader.scrolled || reader.dwelled)
  ) {
    return true;
  }
  const snapshots = Array.isArray(payload.snapshots) ? payload.snapshots : [];
  for (const snapshot of snapshots) {
    if (!snapshot || !Array.isArray(snapshot.videos)) continue;
    for (const video of snapshot.videos) {
      if (!video || typeof video !== 'object') continue;
      const duration = Number(video.duration) || 0;
      const position = Number(video.currentTime) || 0;
      if (video.ended) return true;
      if (duration > 0 && position >= duration * 0.9 && position >= 5) return true;
    }
  }
  return false;
}

function observationMergeKey(item) {
  if (!item || item.kind !== 'observe') return '';
  const meta = item.meta && typeof item.meta === 'object' ? item.meta : {};
  const tabId = meta.browserTabId === undefined || meta.browserTabId === null
    ? String(meta.clientTabId || (item.payload && item.payload.tab_id) || '')
    : String(meta.browserTabId);
  if (!tabId) return '';
  const series = observationSeriesKey(item.payload);
  if (!series && isObservationCompletion(item)) return '';
  return tabId + '|' + (series || 'page');
}

function coalesceObservationQueue(item) {
  const mergeKey = observationMergeKey(item);
  if (!mergeKey) return false;
  let start = state.queue.length;
  while (start > 0) {
    if (observationMergeKey(state.queue[start - 1]) !== mergeKey) break;
    start -= 1;
  }
  if (start === state.queue.length) return false;
  const group = state.queue.splice(start);
  const all = group.concat([item]);
  let completion = null;
  let completionNumber = NaN;
  for (const candidate of all) {
    if (!isObservationCompletion(candidate)) continue;
    const number = observationUnitNumber(candidate.payload);
    if (!completion) {
      completion = candidate;
      completionNumber = number;
      continue;
    }
    if (Number.isFinite(number) && (!Number.isFinite(completionNumber) || number >= completionNumber)) {
      completion = candidate;
      completionNumber = number;
    } else if (!Number.isFinite(number) && !Number.isFinite(completionNumber)) {
      completion = candidate;
    }
  }
  if (completion && completion !== item) {
    // Send the last completed unit first, then the current page state (for
    // example: "finished chapter 24" and "currently on chapter 25").
    state.queue.push(completion, item);
  } else {
    state.queue.push(item);
  }
  return true;
}

async function enqueue(kind, payload, meta) {
  await loadState();
  const item = {
    kind,
    payload,
    meta: meta || {},
    queuedAt: Date.now(),
  };
  const coalesced = kind === 'observe' && coalesceObservationQueue(item);
  if (!coalesced) state.queue.push(item);
  if (state.queue.length > MAX_QUEUE) {
    state.queue.splice(0, state.queue.length - MAX_QUEUE);
  }
  await persistState(['queue']);
  scheduleSend(0);
}

function notifyTab(item, response, extra) {
  const browserTabId = item && item.meta ? item.meta.browserTabId : null;
  if (!browserTabId) return;
  const message = {
    type: 'atServerResponse',
    tabClientId: item.meta.clientTabId || '',
    seq: item.meta.contentSeq || 0,
    sourceHref: item.meta.href || '',
    ok: !!(response && response.ok !== false),
    response: response || null,
    error: extra && extra.error ? extra.error : '',
  };
  browser.tabs.sendMessage(browserTabId, message).catch(() => {});
}

function scheduleSend(delayMs) {
  if (retryTimer) clearTimeout(retryTimer);
  retryTimer = setTimeout(() => {
    retryTimer = null;
    sendLoop();
  }, Math.max(0, Number(delayMs) || 0));
}

function setLastError(message) {
  const next = String(message || '');
  if (state.lastError === next) return;
  state.lastError = next;
  persistState(['lastError']);
}

async function sendLoop() {
  await loadState();
  if (sending) return;
  if (!state.serverUrl || !state.token) return;
  if (!state.queue.length) return;
  sending = true;
  try {
    while (state.queue.length) {
      const item = state.queue[0];
      const path = item.kind === 'action' ? '/api/mobile/v1/action' : '/api/mobile/v1/observe';
      try {
        const response = await apiRequest(path, {
          method: 'POST',
          body: item.payload,
          auth: true,
          timeoutMs: 15000,
        });
        // The queue can coalesce while this request is in flight, so remove
        // the exact item that was sent instead of blindly shifting the head.
        const sentIndex = state.queue.indexOf(item);
        if (sentIndex !== -1) state.queue.splice(sentIndex, 1);
        persistQueueSoon();
        retryDelayMs = 2000;
        setLastError('');
        mergeEpochs(response);
        notifyTab(item, response);
      } catch (e) {
        const status = Number(e && e.status) || 0;
        const message = (e && e.message) || 'Could not reach the desktop app.';
        if (status === 401 || status === 403) {
          setLastError('Pairing is no longer valid. Generate a new code on the desktop app and pair again.');
          await persistState(['lastError']);
          // Do not discard queued events; they may still be valid after re-pairing.
          scheduleSend(30000);
          break;
        }
        if (status >= 400 && status < 500 && status !== 408 && status !== 425 && status !== 429) {
          // This event can never succeed (bad payload).  Drop it so the queue
          // does not get stuck, and tell the page what happened.
          const badIndex = state.queue.indexOf(item);
          if (badIndex !== -1) state.queue.splice(badIndex, 1);
          persistQueueSoon();
          setLastError(message);
          notifyTab(item, null, { error: message });
          await persistState(['lastError']);
          continue;
        }
        setLastError(message);
        await persistState(['lastError']);
        const delay = retryDelayMs;
        retryDelayMs = Math.min(30000, Math.round(retryDelayMs * 1.6));
        scheduleSend(delay);
        break;
      }
    }
  } finally {
    sending = false;
  }
}

async function pairWithCode(message) {
  await loadState();
  const serverUrl = cleanServerUrl(message.serverUrl);
  if (!serverUrl) return { ok: false, error: 'Enter the server URL shown in Anime Tracker Settings.' };
  if (!/^https?:\/\//i.test(serverUrl)) return { ok: false, error: 'Server URL must start with http:// or https://.' };
  const code = String(message.code || '').trim();
  if (!code) return { ok: false, error: 'Enter the pairing code from Anime Tracker Settings.' };
  const deviceName = String(message.deviceName || 'Android phone').trim() || 'Android phone';
  const previousUrl = state.serverUrl;
  state.serverUrl = serverUrl;
  try {
    const data = await apiRequest('/api/mobile/v1/pair', {
      method: 'POST',
      auth: false,
      body: { code, device_name: deviceName },
    });
    if (!data || !data.token) throw new Error('The server did not return a device token.');
    state.serverUrl = serverUrl;
    state.token = data.token;
    state.deviceId = data.device_id || '';
    state.deviceName = data.device_name || deviceName;
    state.pairedAt = data.created_at || new Date().toISOString();
    state.queue = [];
    state.epochs = {};
    state.lastError = '';
    await persistState();
    retryDelayMs = 2000;
    return { ok: true, deviceId: state.deviceId, deviceName: state.deviceName };
  } catch (e) {
    state.serverUrl = previousUrl;
    return { ok: false, error: (e && e.message) || 'Could not pair with the desktop app.' };
  }
}

async function testConnection() {
  await loadState();
  if (!state.serverUrl) return { ok: false, error: 'Enter the server URL first.' };
  try {
    const health = await apiRequest('/api/mobile/v1/health', { method: 'GET', auth: false });
    if (!state.token) return { ok: true, health, authenticated: false };
    const status = await apiRequest('/api/mobile/v1/status', { method: 'GET', auth: true });
    return { ok: true, health, authenticated: true, device: status.device || null };
  } catch (e) {
    return { ok: false, error: (e && e.message) || 'Could not reach the desktop app.' };
  }
}

function runtimeVersion() {
  try {
    return (browser.runtime.getManifest && browser.runtime.getManifest().version) || '';
  } catch (e) {
    return '';
  }
}

async function checkForUpdates() {
  updateCheckedAt = Date.now();
  if (!browser.runtime || typeof browser.runtime.requestUpdateCheck !== 'function') {
    updateCheckResult = { status: 'not_supported' };
    return updateCheckResult;
  }
  try {
    const result = await browser.runtime.requestUpdateCheck();
    updateCheckResult = result && typeof result === 'object' ? result : { status: 'unknown' };
  } catch (e) {
    updateCheckResult = { status: 'error', error: (e && e.message) || String(e) };
  }
  return updateCheckResult;
}

async function publicStatus() {
  await loadState();
  return {
    paired: !!(state.serverUrl && state.token),
    serverUrl: state.serverUrl,
    deviceId: state.deviceId,
    deviceName: state.deviceName,
    pairedAt: state.pairedAt,
    queueLength: state.queue.length,
    lastError: state.lastError,
    sending,
    extensionVersion: runtimeVersion(),
    updateStatus: updateCheckResult ? updateCheckResult.status : '',
    updateVersion: updateCheckResult && updateCheckResult.version ? updateCheckResult.version : '',
    updateCheckedAt: updateCheckedAt || 0,
  };
}

function isSupportedUrl(url) {
  return SUPPORTED_SITE_RE.test(String(url || ''));
}

async function handleContentObserve(message, sender) {
  if (!sender.tab || sender.frameId !== 0) return { ok: false, error: 'top frame only' };
  const tab = await browser.tabs.get(sender.tab.id).catch(() => sender.tab);
  const tabUrl = (tab && tab.url) || sender.url || '';
  if (!isSupportedUrl(tabUrl)) return { ok: false, error: 'unsupported site' };
  const incoming = message.payload || {};
  const href = String(incoming.href || tabUrl).slice(0, 1900);
  const observedKey = pageKeyFor(href);
  const previousKey = tabContentPage.get(sender.tab.id);
  if (previousKey !== observedKey) {
    pruneVideosForPage(sender.tab.id, observedKey);
    tabContentPage.set(sender.tab.id, observedKey);
  }
  const payload = {
    event_id: newEventId(),
    tab_id: String(incoming.tab_id || message.tabClientId || 'tab').slice(0, 100),
    seq: Math.max(0, Number(incoming.seq) || 0),
    href,
    title: String(incoming.title || '').slice(0, 500),
    visibility: String(incoming.visibility || 'visible').slice(0, 20),
    facts: incoming.facts && typeof incoming.facts === 'object' ? incoming.facts : {},
    snapshots: attachVideos(sender.tab.id, href),
    epochs: currentEpochsPayload(),
  };
  await enqueue('observe', payload, {
    browserTabId: sender.tab.id,
    clientTabId: payload.tab_id,
    contentSeq: payload.seq,
    href: payload.href,
  });
  return { ok: true, queued: true };
}

async function handleContentAction(message, sender) {
  if (!sender.tab || sender.frameId !== 0) return { ok: false, error: 'top frame only' };
  const tab = await browser.tabs.get(sender.tab.id).catch(() => sender.tab);
  const tabUrl = (tab && tab.url) || sender.url || '';
  if (!isSupportedUrl(tabUrl)) return { ok: false, error: 'unsupported site' };
  const incoming = message.payload || {};
  const payload = {
    event_id: newEventId(),
    tab_id: String(incoming.tab_id || message.tabClientId || 'tab').slice(0, 100),
    seq: Math.max(0, Number(incoming.seq) || 0),
    action: String(incoming.action || '').slice(0, 60),
    value: incoming.value === undefined ? null : incoming.value,
    epochs: currentEpochsPayload(),
  };
  await enqueue('action', payload, {
    browserTabId: sender.tab.id,
    clientTabId: payload.tab_id,
    contentSeq: payload.seq,
    href: tabUrl,
  });
  return { ok: true, queued: true };
}

async function handleVideoReport(message, sender) {
  if (!sender.tab) return { ok: false, stop: true };
  const tabId = sender.tab.id;
  let topUrl = tabUrls.get(tabId) || '';
  if (!topUrl) {
    const tab = await browser.tabs.get(tabId).catch(() => null);
    topUrl = (tab && tab.url) || (sender.tab && sender.tab.url) || '';
    if (topUrl) tabUrls.set(tabId, topUrl);
  }
  if (!/https?:\/\/(?:[^/]+\.)?animepahe\.[a-z]+/i.test(String(topUrl || ''))) {
    // Tell the frame script to stop polling itself on unrelated sites.
    return { ok: false, stop: true };
  }
  const videos = Array.isArray(message.videos) ? message.videos.slice(0, 4) : [];
  if (!videos.length) return { ok: false };
  const startedAt = Number(message.startedAt) || 0;
  const navAt = Number(tabNavAt.get(tabId)) || 0;
  if (startedAt && navAt && startedAt < navAt) {
    // The frame document predates the latest top-level navigation; ignore it.
    return { ok: false };
  }
  let frames = tabVideos.get(tabId);
  if (!frames) {
    frames = new Map();
    tabVideos.set(tabId, frames);
  }
  const now = Date.now();
  const frameKey = sender.frameId || 0;
  const previous = frames.get(frameKey);
  let nearEnd = false;
  for (const video of videos) {
    if (!video || typeof video !== 'object') continue;
    const duration = Number(video.duration) || 0;
    const position = Number(video.currentTime) || 0;
    if (video.ended || (duration > 0 && position >= duration * 0.9)) {
      nearEnd = true;
      break;
    }
  }
  frames.set(frameKey, {
    href: String(message.href || '').slice(0, 500),
    videos,
    at: now,
    startedAt,
    pageKey: pageKeyFor(topUrl),
    nearEnd,
  });
  if (nearEnd && !(previous && previous.nearEnd)) {
    // Tell the top frame's content script to observe right away instead of
    // waiting for its idle heartbeat; completion is now in the snapshot.
    browser.tabs.sendMessage(
      tabId,
      { type: 'atVideoProgress', href: String(message.href || '').slice(0, 500) },
      { frameId: 0 }
    ).catch(() => {});
  }
  // Opportunistic pruning of stale frames/tabs.
  for (const [fid, entry] of frames.entries()) {
    if (!entry || now - entry.at > VIDEO_FRESH_MS) frames.delete(fid);
  }
  if (tabVideos.size > 20) {
    const oldest = Array.from(tabVideos.keys())[0];
    if (oldest !== tabId) tabVideos.delete(oldest);
  }
  return { ok: true };
}

browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message !== 'object') return undefined;
  const senderUrl = (sender && sender.url) || '';
  const ownOrigin = browser.runtime.getURL('');
  if (message.type === 'pair' || message.type === 'testConnection' || message.type === 'unpair' || message.type === 'getStatus' || message.type === 'checkUpdates') {
    // Only our own options page may manage pairing/token state.
    if (!senderUrl || !senderUrl.startsWith(ownOrigin)) {
      sendResponse({ ok: false, error: 'Not allowed.' });
      return true;
    }
  }
  let promise = null;
  if (message.type === 'observe') {
    promise = handleContentObserve(message, sender);
  } else if (message.type === 'action') {
    promise = handleContentAction(message, sender);
  } else if (message.type === 'video') {
    promise = handleVideoReport(message, sender);
  } else if (message.type === 'pair') {
    promise = pairWithCode(message);
  } else if (message.type === 'testConnection') {
    promise = testConnection();
  } else if (message.type === 'unpair') {
    promise = (async () => {
      await loadState();
      const old = state.serverUrl;
      state = { ...STORAGE_DEFAULTS, serverUrl: old };
      await persistState();
      retryDelayMs = 2000;
      return { ok: true };
    })();
  } else if (message.type === 'getStatus') {
    promise = publicStatus().then((status) => ({ ok: true, status }));
  } else if (message.type === 'checkUpdates') {
    promise = checkForUpdates().then((result) => ({
      ok: true,
      result,
      version: runtimeVersion(),
    }));
  } else if (message.type === 'contentError') {
    promise = Promise.resolve({ ok: true });
  }
  if (!promise) return undefined;
  promise
    .then((result) => sendResponse(result || { ok: true }))
    .catch((err) => sendResponse({ ok: false, error: (err && err.message) || String(err) }));
  return true;
});

browser.tabs.onRemoved.addListener((tabId) => {
  tabVideos.delete(tabId);
  tabUrls.delete(tabId);
  tabNavAt.delete(tabId);
  tabContentPage.delete(tabId);
});

browser.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (!changeInfo) return;
  if (changeInfo.url) {
    tabUrls.set(tabId, changeInfo.url);
    tabVideos.delete(tabId);
  }
  if (changeInfo.status === 'loading') {
    tabNavAt.set(tabId, Date.now());
    tabVideos.delete(tabId);
  }
});

browser.tabs.onActivated.addListener((info) => {
  if (!info || !info.tabId) return;
  browser.tabs.get(info.tabId).then((tab) => {
    if (tab && tab.url) tabUrls.set(tab.id, tab.url);
  }).catch(() => {});
});

if (browser.browserAction && browser.browserAction.onClicked) {
  browser.browserAction.onClicked.addListener(() => {
    browser.runtime.openOptionsPage().catch(() => {});
  });
}

// Apply extension updates as soon as Firefox has downloaded them.  The offline
// queue and pairing live in storage.local, so a reload keeps all state.
if (browser.runtime.onUpdateAvailable && browser.runtime.onUpdateAvailable.addListener) {
  browser.runtime.onUpdateAvailable.addListener(() => {
    Promise.resolve(persistState())
      .catch(() => {})
      .then(() => {
        try { browser.runtime.reload(); } catch (e) {}
      });
  });
}

function autoCheckForUpdates() {
  if (Date.now() - updateCheckedAt < UPDATE_CHECK_INTERVAL_MS) return;
  checkForUpdates().catch(() => {});
}

// Resume queued events after browser restart / extension reload.
loadState().then(() => {
  if (state.queue.length && state.serverUrl && state.token) scheduleSend(1200);
});
setTimeout(autoCheckForUpdates, 12000);
setInterval(autoCheckForUpdates, UPDATE_CHECK_INTERVAL_MS);
