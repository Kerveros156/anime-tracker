/* Built-in GeckoView bridge for the Anime Tracker Android app.
 *
 * Content scripts never see the paired server URL or token.  Every event is
 * handed to the native Android process, which owns the durable offline outbox
 * and the WorkManager sync loop.  Responses are returned immediately when the
 * desktop is reachable, or drained shortly afterwards when the event had to
 * wait in the native queue.
 */

const STORAGE_DEFAULTS = { epochs: {} };
const VIDEO_FRESH_MS = 6000;
const POLL_INTERVAL_MS = 2500;
const SUPPORTED_SITE_RE = /https?:\/\/(?:[^/]+\.)?(?:weebcentral\.com|animepahe\.[a-z]+)(?::\d+)?\//i;

let state = { ...STORAGE_DEFAULTS };
let loaded = false;
let pollTimer = null;
let pollDueAt = 0;
let polling = false;
let tabVideos = new Map(); // browser tab id -> Map(frameId -> {href, videos, at, startedAt, pageKey})
let tabUrls = new Map();
let tabNavAt = new Map();
let tabContentPage = new Map();

function loadState() {
  if (loaded) return Promise.resolve();
  return browser.storage.local.get(STORAGE_DEFAULTS).then((stored) => {
    state = { ...STORAGE_DEFAULTS, ...(stored || {}) };
    if (!state.epochs || typeof state.epochs !== 'object') state.epochs = {};
    loaded = true;
  }).catch(() => { loaded = true; });
}

function persistState() {
  return browser.storage.local.set({ epochs: state.epochs || {} }).catch(() => {});
}

function newEventId() {
  try {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  } catch (e) {}
  return 'e' + Date.now().toString(36) + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
}

function currentEpochsPayload() {
  const out = {};
  const epochs = state.epochs && typeof state.epochs === 'object' ? state.epochs : {};
  for (const [key, value] of Object.entries(epochs)) {
    const number = Number(value);
    if (Number.isFinite(number)) out[String(key)] = number;
  }
  return out;
}

function mergeEpochs(response) {
  const incoming = response && response.epochs && typeof response.epochs === 'object' ? response.epochs : null;
  if (!incoming) return;
  let changed = false;
  for (const [key, value] of Object.entries(incoming)) {
    const number = Number(value);
    if (!Number.isFinite(number)) continue;
    if (Number(state.epochs[key]) !== number) {
      state.epochs[key] = number;
      changed = true;
    }
  }
  if (changed) persistState();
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

function sendNative(message) {
  return browser.runtime.sendNativeMessage('tracker', message)
    .catch((err) => ({ ok: false, error: (err && err.message) || String(err) }));
}

function notifyTab(item, response, extra) {
  const browserTabId = item && item.meta ? item.meta.browserTabId : null;
  if (browserTabId === null || browserTabId === undefined) return;
  const message = {
    type: 'atServerResponse',
    tabClientId: item.meta.clientTabId || '',
    seq: item.meta.contentSeq || 0,
    sourceHref: item.meta.href || '',
    ok: !!(response && response.ok !== false) && !(extra && extra.error),
    response: response || null,
    error: extra && extra.error ? extra.error : '',
  };
  browser.tabs.sendMessage(browserTabId, message).catch(() => {});
}

function notifyStoredResponse(row) {
  if (!row) return;
  let response = row.response || null;
  if (typeof response === 'string') {
    try { response = JSON.parse(response); } catch (e) { response = null; }
  }
  if (response) mergeEpochs(response);
  const item = {
    meta: {
      browserTabId: row.browserTabId,
      clientTabId: row.clientTabId,
      contentSeq: row.seq,
      href: row.href,
    },
  };
  if (row.error) notifyTab(item, null, { error: row.error });
  else if (response) notifyTab(item, response);
}

function schedulePoll(ms) {
  const delay = Math.max(150, Number(ms) || POLL_INTERVAL_MS);
  const due = Date.now() + delay;
  // Never postpone a poll that is already due sooner: a steady stream of
  // page observations while offline must not starve queued responses.
  if (pollTimer && pollDueAt && due >= pollDueAt) return;
  if (pollTimer) clearTimeout(pollTimer);
  pollDueAt = due;
  pollTimer = setTimeout(() => {
    pollTimer = null;
    pollDueAt = 0;
    pollResponses();
  }, delay);
}

async function pollResponses() {
  if (polling) return;
  polling = true;
  let count = 0;
  try {
    const res = await sendNative({ type: 'drainResponses' });
    const rows = res && Array.isArray(res.responses) ? res.responses : [];
    count = rows.length;
    for (const row of rows) notifyStoredResponse(row);
  } catch (e) {
  } finally {
    polling = false;
    schedulePoll(count ? 200 : POLL_INTERVAL_MS);
  }
}

function isSupportedUrl(url) {
  return SUPPORTED_SITE_RE.test(String(url || ''));
}

async function sendEventToNative(kind, payload, meta) {
  const item = { kind, payload, meta: meta || {} };
  const result = await sendNative({ type: 'event', kind, payload, meta: meta || {} });
  if (result && result.response) {
    mergeEpochs(result.response);
    notifyTab(item, result.response);
  } else if (result && result.error) {
    notifyTab(item, null, { error: result.error });
  }
  schedulePoll(result && result.queued ? 900 : 250);
  return { ok: true, queued: !!(result && result.queued) };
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
  return sendEventToNative('observe', payload, {
    browserTabId: sender.tab.id,
    clientTabId: payload.tab_id,
    contentSeq: payload.seq,
    href: payload.href,
  });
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
  return sendEventToNative('action', payload, {
    browserTabId: sender.tab.id,
    clientTabId: payload.tab_id,
    contentSeq: payload.seq,
    href: tabUrl,
  });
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
    return { ok: false, stop: true };
  }
  const videos = Array.isArray(message.videos) ? message.videos.slice(0, 4) : [];
  if (!videos.length) return { ok: false };
  const startedAt = Number(message.startedAt) || 0;
  const navAt = Number(tabNavAt.get(tabId)) || 0;
  if (startedAt && navAt && startedAt < navAt) return { ok: false };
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
    browser.tabs.sendMessage(
      tabId,
      { type: 'atVideoProgress', href: String(message.href || '').slice(0, 500) },
      { frameId: 0 }
    ).catch(() => {});
  }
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
  let promise = null;
  if (message.type === 'observe') {
    promise = loadState().then(() => handleContentObserve(message, sender));
  } else if (message.type === 'action') {
    promise = loadState().then(() => handleContentAction(message, sender));
  } else if (message.type === 'video') {
    promise = handleVideoReport(message, sender);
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

loadState().then(() => {
  pollResponses();
  setInterval(() => {
    if (document.visibilityState !== 'hidden') sendNative({ type: 'ping' }).catch(() => {});
  }, 30000);
});
