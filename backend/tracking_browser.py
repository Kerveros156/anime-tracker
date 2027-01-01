"""Managed tracking browser subprocess (pywebview + WebView2).

Launched by ``app.tracking`` only while the optional Watch/Read tracking
feature is enabled.  The window is a real Chromium/WebView2 view with its own
profile so the sites' actual players and readers work.  An injected agent in
every frame reports page facts (series, unit pages, episode/chapter lists,
video state and visibility) back to the local backend over loopback HTTP; the
backend decides when to link a series and when to advance progress.

Network requests to known ad/tracker domains (EasyList + EasyPrivacy domain
rules) are blocked with WebView2's WebResourceRequested API.  The window has no
browser chrome and closes with the session; the profile and filter cache live
under ``<data_dir>/tracking`` and are deleted by Settings -> Remove.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import adblock, config  # noqa: E402

logger = logging.getLogger("anime_tracker.tracking_browser")

WINDOW_TITLE = "Anime Tracker - Watch / Read"
_LOCAL_ACTIONS = {"toggle_fullscreen", "exit_fullscreen"}

# Hosts that must never be blocked: the content sites, their image/reader CDNs
# and common video host/player domains (plus media requests, filtered below).
SITE_HOST_SUFFIXES = (
    "weebcentral.com",
    "compsci88.com",
    "animepahe.pw",
    "animepahe.ru",
    "animepahe.com",
    "animepahe.org",
    "animepahe.si",
)
PLAYER_HOST_PREFIXES = (
    "kwik.",
    "filemoon.",
    "streamtape.",
    "dood.",
    "voe.",
    "vidhide.",
    "mp4upload.",
    "mega.nz",
    "googlevideo.com",
    "pbcdn.",
    "cdnfile.",
    "challenges.cloudflare.com",
)

# Static asset hosts the genuine site markup needs (Bootstrap/jQuery/icons).
# Everything else outside SITE/PLAYER hosts is treated as an ad/tracker and
# blocked, even if its rotating domain is not in a filter list yet.
ASSET_HOST_SUFFIXES = (
    "cdn.jsdelivr.net",
)


def _allowed_host(host: str) -> bool:
    host = (host or "").lower().strip(".")
    if not host:
        return False
    for suffix in SITE_HOST_SUFFIXES:
        if host == suffix or host.endswith("." + suffix):
            return True
    for prefix in PLAYER_HOST_PREFIXES:
        if host.startswith(prefix) or host == prefix.rstrip("."):
            return True
    return False


def _asset_host(host: str) -> bool:
    host = (host or "").lower().strip(".")
    if not host:
        return False
    for suffix in ASSET_HOST_SUFFIXES:
        if host == suffix or host.endswith("." + suffix):
            return True
    return False


def _navigable_site_host(host: str) -> bool:
    host = (host or "").lower().strip(".")
    for suffix in SITE_HOST_SUFFIXES:
        if host == suffix or host.endswith("." + suffix):
            return True
    return False


# ---------------------------------------------------------------------------
# Injected page agent
# ---------------------------------------------------------------------------

AGENT_JS_TEMPLATE = r"""
(() => {
  if (window.__atAgentLoaded) return;
  window.__atAgentLoaded = true;

  const inTop = (() => { try { return window.top === window; } catch (e) { return false; } })();
  const frameId = 'f' + Math.random().toString(36).slice(2) + Date.now().toString(36);
  const docId = 'd' + Math.random().toString(36).slice(2) + Date.now().toString(36);
  const post = (payload) => {
    try {
      payload.at = true;
      payload.frameId = frameId;
      payload.ts = Date.now();
      if (window.chrome && window.chrome.webview && window.chrome.webview.postMessage) {
        window.chrome.webview.postMessage(payload);
      }
    } catch (e) {}
  };
  if (!inTop) post({ type: 'debug', msg: 'frame init ' + String(location.href || '').slice(0, 140) });
  // Popup and fake-notification prompts are the main ad nuisance on video
  // hosts. The managed window has no tabs, so window.open is a no-op, and the
  // Notification permission is always denied (no deceptive "Allow" prompt).
  try {
    const noOpen = function () { return null; };
    try { Object.defineProperty(window, 'open', { value: noOpen, writable: false, configurable: false }); }
    catch (e) { try { window.open = noOpen; } catch (e2) {} }
  } catch (e) {}
  try {
    const FakeNotification = function () {};
    FakeNotification.permission = 'denied';
    FakeNotification.requestPermission = function () { return Promise.resolve('denied'); };
    try { Object.defineProperty(window, 'Notification', { value: FakeNotification, writable: false, configurable: false }); }
    catch (e) { try { window.Notification = FakeNotification; } catch (e2) {} }
  } catch (e) {}
  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  const cleanTitle = (s) => norm(s).replace(/^(?:official|read first|read last|premium)\s+/i, '').trim();

  // ---------------------------------------------------------------- overlay UI
  let overlayKey = '';
  let overlayTimer = null;
  let overlayRetryTimer = null;
  let overlayRetries = 0;
  const paintOverlay = (overlay, key) => {
    if (!inTop || overlayKey !== key) return false;
    // Only ever attach to <body> or <html>.  Never append to the Document
    // itself: when an overlay push races with a navigation commit the host
    // div would become document.documentElement and the real page could no
    // longer render (a blank page underneath the overlay).
    const parent = document.body || document.documentElement;
    if (!parent) return false;
    const existing = document.getElementById('anime-tracker-overlay-host');
    if (!overlay) { if (existing) existing.remove(); return true; }
    let host = existing;
    if (!host) {
      host = document.createElement('div');
      host.id = 'anime-tracker-overlay-host';
      host.style.cssText = 'position:fixed;z-index:2147483647;right:14px;bottom:14px;left:14px;max-width:430px;margin-left:auto;pointer-events:none;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;';
      parent.appendChild(host);
    }
    const root = host.shadowRoot || host.attachShadow({ mode: 'open' });
    const tone = overlay.tone || 'brand';
    const accent = tone === 'success' ? '#047857' : tone === 'warn' ? '#b45309' : '#6d28d9';
    const bg = tone === 'success' ? '#ecfdf5' : tone === 'warn' ? '#fffbeb' : '#f5f3ff';
    root.innerHTML = '';
    const card = document.createElement('div');
    card.style.cssText = 'pointer-events:auto;background:#fffdf8;border:2px solid #1a1a1a;border-radius:14px;box-shadow:0 12px 34px rgba(0,0,0,.28);overflow:hidden;color:#172018;';
    const head = document.createElement('div');
    head.style.cssText = 'padding:11px 14px 9px;background:' + bg + ';border-bottom:1.5px solid rgba(26,26,26,.14);';
    const brand = document.createElement('div');
    brand.textContent = 'Anime Tracker';
    brand.style.cssText = 'font-size:10px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:' + accent + ';margin-bottom:4px;';
    const titleEl = document.createElement('div');
    titleEl.textContent = overlay.title || '';
    titleEl.style.cssText = 'font-size:15px;font-weight:800;line-height:1.25;';
    head.append(brand, titleEl);
    const wrap = document.createElement('div');
    wrap.style.cssText = 'padding:11px 14px 13px;';
    if (overlay.body) {
      const body = document.createElement('div');
      body.textContent = overlay.body;
      body.style.cssText = 'font-size:12.5px;line-height:1.5;color:#3c463d;white-space:pre-wrap;';
      wrap.appendChild(body);
    }
    const actions = Array.isArray(overlay.actions) ? overlay.actions : [];
    if (actions.length) {
      const btnWrap = document.createElement('div');
      btnWrap.style.cssText = 'display:flex;flex-direction:column;gap:7px;margin-top:11px;';
      for (const act of actions) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = act.label || 'OK';
        btn.style.cssText = 'cursor:pointer;border-radius:9px;padding:8px 11px;font-size:12.5px;font-weight:700;text-align:left;border:1.5px solid ' + (act.primary ? '#1a1a1a' : 'rgba(26,26,26,.3)') + ';background:' + (act.primary ? '#1a1a1a' : '#fffdf8') + ';color:' + (act.primary ? '#fffdf8' : '#172018') + ';';
        btn.addEventListener('click', (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          post({ type: 'action', action: act.id, value: act.value === undefined ? null : act.value });
        });
        btnWrap.appendChild(btn);
      }
      wrap.appendChild(btnWrap);
    }
    card.append(head, wrap);
    root.appendChild(card);
    return true;
  };
  const renderOverlay = (overlay) => {
    if (!inTop) return false;
    const nextKey = overlay ? JSON.stringify(overlay) : '';
    if (nextKey === overlayKey && overlayRetryTimer === null) return true;
    overlayKey = nextKey;
    overlayRetries = 0;
    if (overlayRetryTimer) { clearTimeout(overlayRetryTimer); overlayRetryTimer = null; }
    if (overlayTimer) { clearTimeout(overlayTimer); overlayTimer = null; }
    if (!overlay) {
      const existing = document.getElementById('anime-tracker-overlay-host');
      if (existing) existing.remove();
      return true;
    }
    const tryPaint = () => {
      overlayRetryTimer = null;
      if (overlayKey !== nextKey) return;
      if (!paintOverlay(overlay, nextKey)) {
        // Document is still loading / being replaced; wait for its root nodes.
        if (overlayRetries++ < 80) overlayRetryTimer = setTimeout(tryPaint, 60);
        return;
      }
      if (overlay.autoHideMs) {
        const ms = Number(overlay.autoHideMs) || 4200;
        overlayTimer = setTimeout(() => {
          overlayKey = '';
          const el = document.getElementById('anime-tracker-overlay-host');
          if (el) el.remove();
        }, ms);
      }
    };
    tryPaint();
    return true;
  };
  window.__atSetOverlay = renderOverlay;

  // Always-available fullscreen control (hides the native title bar) plus
  // F11 / Esc shortcuts.  The worker toggles the real pywebview window.
  const ensureFullscreenButton = () => {
    if (!inTop) return;
    const parent = document.body || document.documentElement;
    if (!parent) return;
    let host = document.getElementById('anime-tracker-fullscreen-host');
    if (!host) {
      host = document.createElement('div');
      host.id = 'anime-tracker-fullscreen-host';
      host.style.cssText = 'position:fixed;z-index:2147483646;right:12px;top:12px;pointer-events:auto;';
      parent.appendChild(host);
    }
    if (host.dataset.atReady === '1') return;
    host.dataset.atReady = '1';
    const root = host.shadowRoot || host.attachShadow({ mode: 'open' });
    root.innerHTML = '';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.title = 'Fullscreen (F11, Esc to exit)';
    btn.setAttribute('aria-label', 'Toggle fullscreen');
    btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/></svg>';
    btn.style.cssText = 'display:flex;align-items:center;justify-content:center;width:32px;height:32px;padding:0;border:1.5px solid rgba(26,26,26,.35);border-radius:9px;background:rgba(255,253,248,.88);color:#172018;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.18);opacity:.72;transition:opacity .15s ease;';
    btn.addEventListener('mouseenter', () => { btn.style.opacity = '1'; });
    btn.addEventListener('mouseleave', () => { btn.style.opacity = '.72'; });
    btn.addEventListener('click', (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      post({ type: 'action', action: 'toggle_fullscreen' });
    });
    root.appendChild(btn);
  };
  try {
    window.addEventListener('keydown', (ev) => {
      if (!inTop) return;
      if (ev.key === 'F11') {
        ev.preventDefault();
        post({ type: 'action', action: 'toggle_fullscreen' });
      } else if (ev.key === 'Escape') {
        post({ type: 'action', action: 'exit_fullscreen' });
      }
    }, true);
  } catch (e) {}

  // ---------------------------------------------------------------- facts
  let pageKey = '';
  let facts = {};
  let factsVersion = 0;
  let sentFactsVersion = -1;
  let lastFactsJson = '{}';
  let latestWeebSeries = null;
  let latestAnimeSeries = null;
  let autoLoadKey = '';
  const setFacts = (next) => {
    const obj = next || {};
    let json = '';
    try { json = JSON.stringify(obj); } catch (e) { json = ''; }
    if (json && json === lastFactsJson) return;
    lastFactsJson = json;
    facts = obj;
    factsVersion += 1;
  };

  const fetchText = async (url, headers) => {
    const res = await fetch(url, { credentials: 'include', headers: headers || {} });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    return await res.text();
  };

  const parseWeebSearch = (html) => {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const out = [];
    const seen = new Set();
    const anchors = doc.querySelectorAll('a[href*="/series/"]');
    for (const a of anchors) {
      let url;
      try { url = new URL(a.getAttribute('href'), location.origin).href; } catch (e) { continue; }
      const m = url.match(/^https?:\/\/(?:www\.)?weebcentral\.com\/series\/([A-Za-z0-9]+)/i);
      if (!m) continue;
      const canonical = location.origin + '/series/' + m[1];
      if (seen.has(canonical)) continue;
      const title = cleanTitle(a.textContent || a.getAttribute('title') || '');
      if (!title) continue;
      const card = a.closest('article') || a.closest('.bg-base-300') || a.parentElement;
      let context = card ? norm(card.textContent) : title;
      if (context.length > 420) context = context.slice(0, 420);
      const yearMatch = context.match(/year\s*:?\s*((?:19|20)\d{2})/i);
      seen.add(canonical);
      out.push({
        url: canonical,
        title,
        context,
        year: yearMatch ? Number(yearMatch[1]) : undefined,
      });
    }
    return out;
  };

  const collectWeebSeriesUnitsFromDoc = (root, base) => {
    const out = [];
    const seen = new Set();
    for (const a of root.querySelectorAll('a[href*="/chapters/"]')) {
      let url;
      try { url = new URL(a.getAttribute('href'), base).href; } catch (e) { continue; }
      if (seen.has(url)) continue;
      const text = norm((a.textContent || '') + ' ' + (a.getAttribute('title') || ''));
      // WeebCentral labels chapters "Chapter N", but manhwa titles often use
      // "Episode N" (or "Ch. N"); treat all of them as chapters.
      const m = text.match(/(?:^|\b)(?:chapter|episode|ch\.?)\s*#?\s*([0-9]+(?:\.[0-9]+)?)/i);
      if (!m) continue;
      const num = Number(m[1]);
      if (!Number.isFinite(num)) continue;
      seen.add(url);
      out.push({ url, number: num, label: 'Chapter ' + m[1] });
    }
    return out;
  };

  const refreshWeebcentral = () => {
    const path = location.pathname;
    const origin = location.origin;

    let m = path.match(/^\/chapters\/([A-Za-z0-9]+)/i);
    if (m) {
      pageKey = 'ch:' + m[1];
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
        seriesTitle = cleanTitle(a.textContent || '');
        break;
      }
      if (!seriesTitle) {
        seriesTitle = titleParts.filter((p) => !/weeb\s*central/i.test(p) && !/(?:chapter|episode|ch\.)/i.test(p))[0] || '';
        seriesTitle = cleanTitle(seriesTitle);
      }
      if (number !== null && seriesKey) {
        setFacts({
          pageUnit: {
            number,
            label: label || ('Chapter ' + number),
            seriesKey,
            seriesUrl,
            seriesTitle,
          },
        });
      }
      return;
    }

    m = path.match(/^\/series\/([A-Za-z0-9]+)/i);
    if (m) {
      const key = 'series:' + m[1];
      const h1 = document.querySelector('h1');
      const title = cleanTitle((h1 && h1.textContent) || String(document.title || '').split('|')[0] || '');
      const seriesUrl = origin + '/series/' + m[1];
      const series = { key: m[1], url: seriesUrl, title };
      latestWeebSeries = series;
      if (key !== pageKey) {
        pageKey = key;
        setFacts({ series, unitsBusy: true, units: [] });
        fetchText(seriesUrl + '/full-chapter-list', { 'HX-Request': 'true' })
          .then((html) => {
            if (pageKey !== key) return;
            const doc = new DOMParser().parseFromString(html, 'text/html');
            let units = collectWeebSeriesUnitsFromDoc(doc, origin);
            if (!units.length) units = collectWeebSeriesUnitsFromDoc(document, origin);
            const current = (latestWeebSeries && latestWeebSeries.key === m[1]) ? latestWeebSeries : series;
            setFacts({ series: current, unitsBusy: false, units });
            snapshot();
          })
          .catch(() => {
            if (pageKey !== key) return;
            const units = collectWeebSeriesUnitsFromDoc(document, origin);
            const current = (latestWeebSeries && latestWeebSeries.key === m[1]) ? latestWeebSeries : series;
            setFacts({ series: current, unitsBusy: false, units });
            snapshot();
          });
      } else if (facts.series && facts.series.key === m[1]) {
        if (title && facts.series.title !== title) {
          setFacts(Object.assign({}, facts, { series }));
        }
      }
      return;
    }

    if (/^\/search/i.test(path)) {
      const params = new URLSearchParams(location.search);
      const searchInput = document.querySelector('#advanced-search-form input[name="text"], input[name="text"], input[name="query"], input[name="q"]');
      let query = (params.get('text') || params.get('query') || params.get('q') || '').trim()
        || (searchInput && searchInput.value ? searchInput.value.trim() : '');
      const rawQueries = [query];
      const fb = (params.get('at_fallback') || '').trim();
      if (fb) rawQueries.push(fb);
      for (const alt of params.getAll('at_alt')) {
        const value = (alt || '').trim();
        if (value) rawQueries.push(value);
      }
      const queries = [];
      const seenQ = new Set();
      for (const value of rawQueries) {
        const lower = value.toLowerCase();
        if (!value || seenQ.has(lower)) continue;
        seenQ.add(lower);
        queries.push(value);
      }
      const key = 'search:' + queries.map((q) => q.toLowerCase()).join('|');
      if (key !== pageKey) {
        pageKey = key;
        if (!queries.length) {
          setFacts({ searchDone: false, searchCandidates: [] });
          return;
        }
        setFacts({ searchDone: false });
        const fetchQuery = (q) => fetchText(
          origin + '/search/data?display_mode=Full+Display&text=' + encodeURIComponent(q) + '&sort=Best+Match',
          { 'HX-Request': 'true' }
        ).then((html) => parseWeebSearch(html));
        Promise.all(queries.map((q) => fetchQuery(q).catch(() => [])))
          .then((pages) => {
            if (pageKey !== key) return;
            const candidates = [];
            const seenUrls = new Set();
            for (const page of pages) {
              for (const cand of page) {
                if (!cand || !cand.url || seenUrls.has(cand.url)) continue;
                seenUrls.add(cand.url);
                candidates.push(cand);
              }
            }
            if (!candidates.length) {
              for (const cand of parseWeebSearch(document.documentElement.innerHTML)) {
                if (!cand || !cand.url || seenUrls.has(cand.url)) continue;
                seenUrls.add(cand.url);
                candidates.push(cand);
              }
            }
            setFacts({ searchDone: true, searchCandidates: candidates, searchError: candidates.length === 0 });
            snapshot();
          });
        return;
      }
      if (facts && facts.searchDone && (!facts.searchCandidates || !facts.searchCandidates.length)) {
        const cands = parseWeebSearch(document.documentElement.innerHTML);
        if (cands.length) setFacts({ searchDone: true, searchCandidates: cands, searchError: false });
      }
      return;
    }

    if (pageKey !== 'weeb:other') {
      pageKey = 'weeb:other';
      setFacts({});
    }
  };

  // ---------------------------------------------------------------- animepahe
  const scrapeAnimeSearchLinks = (root) => {
    const out = [];
    const seen = new Set();
    for (const a of root.querySelectorAll('a[href*="/anime/"]')) {
      let u;
      try { u = new URL(a.getAttribute('href'), location.origin); } catch (e) { continue; }
      const m = u.pathname.match(/^\/anime\/([0-9a-fA-F-]+)/);
      if (!m) continue;
      const key = m[1];
      if (seen.has(key)) continue;
      const title = cleanTitle(a.textContent || a.getAttribute('title') || '');
      if (!title) continue;
      const card = a.closest('.col, .anime-card, article, li') || a.parentElement;
      let context = card ? norm(card.textContent) : title;
      if (context.length > 300) context = context.slice(0, 300);
      const yearMatch = context.match(/((?:19|20)\d{2})/);
      seen.add(key);
      out.push({
        url: location.origin + '/anime/' + key,
        title,
        context,
        year: yearMatch ? Number(yearMatch[1]) : undefined,
      });
    }
    return out;
  };

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const readTargetHints = () => {
    try {
      const hash = String(location.hash || '').replace(/^#/, '');
      const params = new URLSearchParams(hash);
      const target = Number(params.get('at-target')) || 0;
      const seasonOffset = Number(params.get('at-season-offset')) || 0;
      const seasonLen = Number(params.get('at-season-len')) || 0;
      return {
        target: target > 0 ? target : null,
        seasonOffset: seasonOffset > 0 ? seasonOffset : 0,
        seasonLen: seasonLen > 0 ? seasonLen : 0,
      };
    } catch (e) {
      return { target: null, seasonOffset: 0, seasonLen: 0 };
    }
  };
  const readTargetHint = () => readTargetHints().target;
  // Same headers jQuery's $.getJSON (used by the site itself) sends; the API
  // sits behind Cloudflare which can reject a bare fetch() with HTTP 403.
  const animeApiFetch = (url) => fetch(url, {
    credentials: 'include',
    headers: {
      'Accept': 'application/json, text/javascript, */*; q=0.01',
      'X-Requested-With': 'XMLHttpRequest',
    },
  });
  const fetchAnimePage = async (key, page, tries) => {
    const attempts = Math.max(1, Number(tries) || 2);
    let lastErr = null;
    for (let attempt = 0; attempt < attempts; attempt++) {
      try {
        const res = await animeApiFetch(
          location.origin + '/api?m=release&id=' + encodeURIComponent(key) + '&sort=episode_asc&page=' + page,
        );
        if (res.status === 403 || res.status === 408 || res.status === 425 || res.status === 429 || res.status >= 500) {
          let detail = '';
          try { detail = String(await res.text()).replace(/\s+/g, ' ').slice(0, 90); } catch (e) {}
          lastErr = new Error('HTTP ' + res.status + (detail ? ' (' + detail + ')' : ''));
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
  };
  const animeUnitsFromPage = (data, key) => {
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
  };
  // AnimePahe paginates releases 30 per page.  Some seasons continue numbering
  // from the previous season (e.g. Episodes 26-37 for a 12-episode season 2),
  // so read page 1 first to learn the numbering offset before picking the page
  // that holds the requested local episode.
  const fetchAnimeUnits = async (key, opts) => {
    opts = opts || {};
    const tries = Number(opts.tries) || 2;
    const findSuffix = opts.findUrlSuffix ? String(opts.findUrlSuffix).toLowerCase() : '';
    const units = [];
    if (findSuffix) {
      let page = 1;
      const maxPage = 50;
      let first = true;
      while (page <= maxPage) {
        if (!first) await sleep(300);
        first = false;
        const parsed = animeUnitsFromPage(await fetchAnimePage(key, page, tries), key);
        const match = parsed.units.find((u) => u.url.toLowerCase().endsWith(findSuffix));
        if (match) return [match];
        if (parsed.empty || page >= parsed.lastPage) break;
        page += 1;
      }
      return [];
    }
    const targetLocal = Math.max(1, Number(opts.target) || 1);
    const seasonOffset = Math.max(0, Number(opts.seasonOffset) || 0);
    const firstParsed = animeUnitsFromPage(await fetchAnimePage(key, 1, tries), key);
    units.push(...firstParsed.units);
    const nums = firstParsed.units
      .map((u) => Number(u.number))
      .filter((n) => Number.isFinite(n) && n >= 0);
    // Continued numbering can be relative to this series page (offset
    // min(page1)-1) or aligned with the entry's cumulative seasons (offset
    // seasonOffset, possibly with earlier season rows sharing the page).  Fetch
    // enough pages to cover the requested local target under both hypotheses.
    const listIndexes = [targetLocal];
    if (nums.length) {
      const minNum = Math.min(...nums);
      if (minNum > 1 && seasonOffset > 0) {
        const alignedIndex = seasonOffset + targetLocal - minNum + 1;
        if (alignedIndex > 0) listIndexes.push(alignedIndex);
      }
    }
    const targetPage = Math.max(1, ...listIndexes.map((index) => Math.floor((Math.max(1, index) - 1) / 30) + 1));
    const lastPage = Math.max(1, Number(firstParsed.lastPage) || 1);
    const maxPage = Math.min(lastPage, targetPage + 1);
    for (let page = 2; page <= maxPage; page++) {
      await sleep(300);
      const parsed = animeUnitsFromPage(await fetchAnimePage(key, page, tries), key);
      units.push(...parsed.units);
      if (parsed.empty) break;
    }
    return units;
  };

  const findAnimeSearchInput = () => document.querySelector(
    'input[name="q"], input[name="query"], input[type="search"], input[placeholder*="Search" i], #search-input'
  );

  const trySiteSearch = (query) => {
    const input = findAnimeSearchInput();
    if (!input) return false;
    try {
      input.focus();
      input.value = query;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
      return true;
    } catch (e) {
      return false;
    }
  };
  const prefillSiteSearch = (query) => {
    const input = findAnimeSearchInput();
    if (!input || !query) return;
    try {
      if (!String(input.value || '').trim()) {
        input.value = query;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
    } catch (e) {}
  };

  const refreshAnimepahe = () => {
    const path = location.pathname;
    const origin = location.origin;

    let pm = path.match(/^\/play\/([0-9a-fA-F-]+)\/([A-Za-z0-9]+)/i);
    if (pm) {
      const key = 'play:' + pm[1] + ':' + pm[2];
      const first = key !== pageKey;
      pageKey = key;
      const titleParts = String(document.title || '').split(/\s*[|\u2013\u2014]\s*/).map(norm).filter(Boolean);
      let seriesTitle = titleParts.find((p) => !/episode|animepahe/i.test(p)) || '';
      if (!seriesTitle) {
        const h1 = document.querySelector('h1, .anime-title, .title');
        if (h1) seriesTitle = cleanTitle(h1.textContent);
      }
      const h1 = document.querySelector('h1');
      const bodyText = norm((h1 ? h1.textContent : '') + ' ' + (document.body ? document.body.innerText.slice(0, 1500) : ''));
      let number = null;
      let label = '';
      const mm = bodyText.match(/(?:episode|ep\.?)\s*([0-9]+(?:\.[0-9]+)?)/i)
        || String(document.title || '').match(/(?:episode|ep\.?)\s*([0-9]+(?:\.[0-9]+)?)/i);
      if (mm) { number = Number(mm[1]); label = 'Episode ' + mm[1]; }
      const seriesUrl = origin + '/anime/' + pm[1];
      const build = (num, lbl) => ({
        pageUnit: { number: num, label: lbl, seriesKey: pm[1], seriesUrl, seriesTitle },
      });
      if (number !== null) setFacts(build(number, label));
      // AnimePahe gates the embedded player behind a "Click to load" tile.
      // Press it for the user so the real site player starts loading.
      const loader = document.querySelector('.click-to-load');
      if (loader && loader.getAttribute('data-url')) {
        const loaderKey = key + '|' + loader.getAttribute('data-url');
        if (autoLoadKey !== loaderKey) {
          autoLoadKey = loaderKey;
          setTimeout(() => {
            try {
              if (pageKey === key && document.querySelector('.click-to-load') === loader) {
                post({ type: 'debug', msg: 'auto-clicking play loader ' + loaderKey.slice(-24) });
                loader.click();
              }
            } catch (e) {}
          }, 700);
        }
      }
      if (first) {
        fetchAnimeUnits(pm[1], { findUrlSuffix: '/' + pm[2].toLowerCase() })
          .then((units) => {
            if (pageKey !== key) return;
            const found = units.find((u) => u.url.toLowerCase().endsWith('/' + pm[2].toLowerCase()));
            if (found && (number === null || (facts.pageUnit || {}).number !== found.number)) {
              setFacts(build(found.number, found.label));
              snapshot();
            }
          })
          .catch((e) => {
            post({ type: 'log', msg: 'AnimePahe play episode lookup failed: ' + ((e && e.message) || e) });
          });
      }
      return;
    }

    const sm = path.match(/^\/anime\/([0-9a-fA-F-]+)/i);
    if (sm) {
      const key = 'anime:' + sm[1];
      const first = key !== pageKey;
      pageKey = key;
      const h1 = document.querySelector('h1');
      const seriesTitle = cleanTitle((h1 && h1.textContent) || String(document.title || '').split(/\s*[|\u2013\u2014]\s*/)[0] || '');
      const seriesUrl = origin + '/anime/' + sm[1];
      const series = { key: sm[1], url: seriesUrl, title: seriesTitle };
      latestAnimeSeries = series;
      if (first) {
        setFacts({ series, unitsBusy: true, units: [] });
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
        const pushUnits = (units) => {
          if (pageKey !== key) return;
          setFacts({ series: currentSeries(), unitsBusy: false, units });
          snapshot();
        };
        const finishUnits = (units) => {
          if (pageKey !== key || unitsDone) return;
          unitsDone = true;
          pushUnits(units);
        };
        const waitForDomReady = () => new Promise((resolve) => {
          if (document.readyState !== 'loading') { resolve(); return; }
          let done = false;
          const go = () => { if (!done) { done = true; resolve(); } };
          try {
            document.addEventListener('DOMContentLoaded', go, { once: true });
            window.addEventListener('load', go, { once: true });
          } catch (e) {}
          setTimeout(go, 1200);
          setTimeout(go, 2500);
        });
        // The API sits behind Cloudflare and can answer 403 for a while (or
        // the page's own request can be the one that fails).  Keep retrying
        // with backoff while also polling the episode links the site renders
        // itself, so a transient rejection doesn't leave the app with "no
        // episodes found".
        const loadUnits = async () => {
          await waitForDomReady();
          let loggedFailure = false;
          for (let round = 0; round < 6 && pageKey === key && !unitsDone; round++) {
            if (round > 0) await sleep(round === 1 ? 900 : (round === 2 ? 1800 : 3000));
            if (pageKey !== key || unitsDone) return;
            try {
              const hints = readTargetHints();
              const units = await fetchAnimeUnits(sm[1], {
                target: hints.target || 1,
                seasonOffset: hints.seasonOffset,
                seasonLen: hints.seasonLen,
                tries: 2,
              });
              if (units.length) { finishUnits(units); return; }
            } catch (e) {
              if (!loggedFailure) {
                loggedFailure = true;
                post({ type: 'log', msg: 'AnimePahe episode list API failed: ' + ((e && e.message) || e) });
              }
            }
            if (pageKey !== key || unitsDone) return;
            const domUnits = scrapeDomUnits();
            if (domUnits.length) { finishUnits(domUnits); return; }
          }
          if (pageKey !== key || unitsDone) return;
          finishUnits([]);
          // Last resort: keep watching for the list to appear/recover while
          // the user stays on this series page (for ~60s after giving up).
          let late = 0;
          const latePoll = () => {
            if (pageKey !== key || late >= 12) return;
            setTimeout(() => {
              if (pageKey !== key) return;
              late += 1;
              const domUnits = scrapeDomUnits();
              if (domUnits.length) { pushUnits(domUnits); return; }
              fetchAnimeUnits(sm[1], {
                target: readTargetHints().target || 1,
                seasonOffset: readTargetHints().seasonOffset,
                seasonLen: readTargetHints().seasonLen,
                tries: 1,
              })
                .then((units) => {
                  if (pageKey !== key) return;
                  if (units.length) pushUnits(units);
                  else latePoll();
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

    const params = new URLSearchParams(location.search);
    let query = (params.get('at_query') || params.get('q') || params.get('query') || '').trim();
    if (!query) {
      const input = findAnimeSearchInput();
      if (input && input.value && input.value.trim()) query = input.value.trim();
    }
    const rawQueries = [query];
    const fb = (params.get('at_fallback') || '').trim();
    if (fb) rawQueries.push(fb);
    for (const alt of params.getAll('at_alt')) {
      const value = (alt || '').trim();
      if (value) rawQueries.push(value);
    }
    const queries = [];
    const seenQ = new Set();
    for (const value of rawQueries) {
      const lower = value.toLowerCase();
      if (!value || seenQ.has(lower)) continue;
      seenQ.add(lower);
      queries.push(value);
    }
    const key = 'search:' + queries.map((q) => q.toLowerCase()).join('|');
    if (key !== pageKey) {
      pageKey = key;
      if (!queries.length) {
        setFacts({ searchDone: false, searchCandidates: [] });
        return;
      }
      setFacts({ searchDone: false });
      const finish = (cands, err) => {
        if (pageKey !== key) return;
        setFacts({ searchDone: true, searchCandidates: cands, searchError: !!err && !cands.length });
        snapshot();
      };
      const parseCands = (data) => {
        const items = Array.isArray(data) ? data : (Array.isArray(data.data) ? data.data : []);
        const cands = [];
        for (const item of items) {
          // AnimePahe's site routes use the series `session` slug
          // (a UUID); the numeric `id` is only an internal database key.
          const id = item.session || item.slug || item.id || item.anime_id;
          const title = cleanTitle(item.title || item.name || '');
          if (!id || !title) continue;
          const context = [
            item.year ? 'Year: ' + item.year : '',
            item.type || '',
            item.status || '',
          ].filter(Boolean).join(' ');
          cands.push({
            url: origin + '/anime/' + id,
            title,
            context: context || title,
            year: item.year || undefined,
          });
        }
        return cands;
      };
      const fetchCands = (q) => animeApiFetch(origin + '/api?m=search&q=' + encodeURIComponent(q))
        .then((res) => {
          if (!res.ok) throw new Error('HTTP ' + res.status);
          return res.json();
        })
        .then(parseCands);
      const siteSearchFallback = () => {
        prefillSiteSearch(query);
        if (trySiteSearch(query)) setTimeout(() => finish(scrapeAnimeSearchLinks(document), true), 2600);
        else finish([], true);
      };
      prefillSiteSearch(query);
      const tryQueries = async () => {
        for (const candidateQuery of queries) {
          if (pageKey !== key) return;
          try {
            const cands = await fetchCands(candidateQuery);
            if (pageKey !== key) return;
            if (cands.length) { finish(cands, false); return; }
          } catch (e) {}
        }
        if (pageKey === key) siteSearchFallback();
      };
      tryQueries();
      return;
    }
    if (facts && facts.searchDone && (!facts.searchCandidates || !facts.searchCandidates.length) && query) {
      const cands = scrapeAnimeSearchLinks(document);
      if (cands.length) setFacts({ searchDone: true, searchCandidates: cands, searchError: false });
    }
  };

  // ---------------------------------------------------------------- snapshot
  const collectVideos = () => {
    const out = [];
    let vids = [];
    try { vids = Array.from(document.querySelectorAll('video')); } catch (e) {}
    for (const v of vids) {
      try {
        out.push({
          duration: Number(v.duration) || 0,
          currentTime: Number(v.currentTime) || 0,
          ended: !!v.ended,
          paused: !!v.paused,
        });
      } catch (e) {}
    }
    return out;
  };

  const detectChallenge = () => {
    try {
      const t = String(document.title || '').toLowerCase();
      if (t === 'just a moment...' || t === 'just a moment' || t.indexOf('attention required') !== -1) return true;
      if (document.querySelector('#challenge-running, #cf-challenge-running, #challenge-stage, .cf-browser-verification')) return true;
    } catch (e) {}
    return false;
  };

  // Hide in-page ad overlays ("Confirm that you're OVER 18 and click ALLOW",
  // fake notification gates, ...).  Real Cloudflare/Turnstile checks are
  // explicitly left alone.
  const AD_OVERLAY_RE = /(over\s*18|confirm\s+that\s+you.{0,40}(?:allow|18)|click\s+["'\u201c\u201d]?allow|allow\s+(?:notifications?|to\s+(?:view|continue|watch))|enable\s+notifications|show\s+notifications|verify\s+you\s+are\s+(?:human|18|over)|prove\s+you.{0,30}(?:human|robot)|not\s+a\s+robot|age\s+verification|turn\s+on\s+notifications|press\s+allow)/i;
  const cleanAdOverlays = () => {
    try {
      if (/(^|\.)cloudflare\.com$/i.test(location.hostname || '')) return;
      if (inTop && detectChallenge()) return;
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
        if (el.closest && el.closest('#anime-tracker-overlay-host')) continue;
        for (let i = 0; i < 8 && el && el !== document.body && el !== document.documentElement; i++, el = el.parentElement) {
          let st;
          try { st = getComputedStyle(el); } catch (e) { break; }
          const z = parseInt(st.zIndex || '0', 10) || 0;
          const r = el.getBoundingClientRect();
          const fixed = st.position === 'fixed';
          const floating = fixed || (st.position === 'absolute' && z >= 100) || z >= 1000;
          if (floating && r.width >= 120 && r.height >= 60 && !el.querySelector('video')) {
            post({ type: 'debug', msg: 'hid ad overlay ' + el.tagName + ' ' + String(el.id || el.className || '').replace(/\s+/g, '.').slice(0, 50) });
            try { el.style.setProperty('display', 'none', 'important'); } catch (e) { try { el.remove(); } catch (e2) {} }
            return;
          }
        }
      }
    } catch (e) {}
  };

  let readerEndHref = '';
  const collectReader = () => {
    if (!inTop) return null;
    const docEl = document.documentElement;
    if (!docEl) return null;
    const vh = window.innerHeight || docEl.clientHeight || 0;
    if (vh <= 0) return { available: true, ready: false, atEnd: false, scrolled: false, short: false, progress: 0, mode: 'strip' };
    const scrollY = window.scrollY || window.pageYOffset || 0;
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

    // Paged readers show one page (or a two-page spread) at a time instead of
    // a scrollable strip.  Detect them from page-marker attributes/hidden
    // inputs and require the reader to actually advance to the final page.
    let maxInput = null;
    try { maxInput = document.getElementById('max_page') || el.querySelector('#max_page'); } catch (e) { maxInput = null; }
    const parsedMax = maxInput ? parseInt(maxInput.value, 10) : NaN;
    let pagedMax = Number.isFinite(parsedMax) && parsedMax > 0 ? parsedMax : 0;
    let pagedCurrent = 0;
    let pagedMarkers = false;
    let maxSeen = 0;
    let visiblePages = new Set();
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
    // Alpine reactive state is the most accurate source for page mode.  Fall
    // back to the single visible page marker; if several markers are visible
    // Alpine has not hidden the other pages yet, so the reader isn't ready.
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

    const ready = pageReady && (imgs.length > 0 || textLen > 250);
    if (!ready) return { available: true, ready: false, atEnd: false, scrolled: false, short: false, progress: 0, mode: 'strip' };
    const rect = el.getBoundingClientRect();
    const top = rect.top + scrollY;
    const bottom = rect.bottom + scrollY;
    const contentHeight = Math.max(0, bottom - top);
    const scrollable = contentHeight > vh * 1.08;
    const lastImg = imgs.length ? imgs[imgs.length - 1] : null;
    const imagesReady = !lastImg || lastImg.complete;
    const margin = Math.max(48, Math.min(180, vh * 0.15));
    const reachedEnd = !scrollable || (scrollY + vh >= bottom - margin);
    if (scrollable && reachedEnd && imagesReady) readerEndHref = location.href;
    const atEnd = Boolean(reachedEnd && imagesReady && (scrollable ? readerEndHref === location.href : true));
    const scrolled = scrollY > 24;
    const span = Math.max(1, bottom - vh);
    const progress = !scrollable ? 1 : Math.max(0, Math.min(1, scrollY / span));
    return {
      available: true,
      ready: true,
      atEnd,
      scrolled,
      short: !scrollable,
      progress: Number(progress.toFixed(3)),
      mode: 'strip',
      contentHeight: Math.round(contentHeight),
      scrollY: Math.round(scrollY),
    };
  };

  const snapshot = () => {
    try {
      const dbg = (() => {
        if (!window.__atDebugSnapshot) return { ready: document.readyState };
        try { return { ready: document.readyState, bg: getComputedStyle(document.body || document.documentElement).backgroundColor, textLen: document.body ? document.body.innerText.length : -1, bodyLen: document.body ? document.body.innerHTML.length : -1, htmlLen: document.documentElement ? document.documentElement.outerHTML.length : -1 }; } catch (e) { return { err: String(e) }; }
      })();
      const payload = {
        type: 'snapshot',
        docId,
        top: inTop,
        href: location.href,
        title: document.title,
        visibility: document.visibilityState || 'visible',
        videos: collectVideos(),
        reader: collectReader(),
        factsVersion,
        dbg,
      };
      if (factsVersion !== sentFactsVersion) {
        payload.facts = facts;
        sentFactsVersion = factsVersion;
      }
      post(payload);
    } catch (e) {}
  };

  const adapterFor = () => {
    const host = location.hostname.toLowerCase();
    if (/(^|\.)weebcentral\.com$/.test(host)) return 'weebcentral';
    if (/(^|\.)animepahe\.[a-z]+$/.test(host)) return 'animepahe';
    return '';
  };

  let lastCleanAt = 0;
  const tick = () => {
    try {
      const nowMs = Date.now();
      if (nowMs - lastCleanAt > 1200) {
        lastCleanAt = nowMs;
        cleanAdOverlays();
      }
      if (inTop) {
        const adapter = adapterFor();
        if (adapter === 'weebcentral') { refreshWeebcentral(); ensureFullscreenButton(); }
        else if (adapter === 'animepahe') { refreshAnimepahe(); ensureFullscreenButton(); }
        else if (pageKey !== 'other') { pageKey = 'other'; setFacts({}); }
        if (detectChallenge() && !(facts && facts.challenge)) {
          facts = Object.assign({}, facts, { challenge: true });
          factsVersion += 1;
        }
      }
      snapshot();
    } catch (e) {}
  };
  tick();
  // Server-rendered pages (and SPAs once their shell is parsed) are ready
  // much sooner than the regular poll; tick on load events and a couple of
  // early checkpoints so facts/actions reach the app without a full second of
  // dead time.  Calls are cheap and the host coalesces bursts.
  let scrollSnapshotTimer = null;
  const scheduleSnapshot = () => {
    if (!inTop || scrollSnapshotTimer) return;
    scrollSnapshotTimer = setTimeout(() => {
      scrollSnapshotTimer = null;
      snapshot();
    }, 160);
  };
  try {
    document.addEventListener('DOMContentLoaded', () => { tick(); setTimeout(tick, 180); });
    window.addEventListener('load', () => tick());
    window.addEventListener('scroll', scheduleSnapshot, { passive: true });
    window.addEventListener('resize', scheduleSnapshot);
    window.addEventListener('click', scheduleSnapshot, true);
    window.addEventListener('keydown', scheduleSnapshot, true);
    document.addEventListener('load', scheduleSnapshot, true);
    setTimeout(tick, 180);
    setTimeout(tick, 480);
  } catch (e) {}
  setInterval(tick, 900);
})();
"""


def build_agent_js() -> str:
    js = AGENT_JS_TEMPLATE
    if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
        js = "window.__atDebugSnapshot = true;\n" + js
    return js


# ---------------------------------------------------------------------------
# pywebview / WebView2 helpers
# ---------------------------------------------------------------------------


def _configure_pywebview():
    """Force pywebview to use EdgeChromium/WebView2 (never MSHTML)."""

    import webview
    import webview.platforms.winforms as wf
    from webview.platforms import edgechromium

    wf.is_chromium = True
    wf.Chromium = edgechromium
    try:
        from launcher import _webview2_runtime_path

        runtime = _webview2_runtime_path()
    except Exception:
        runtime = None
    if runtime:
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = runtime
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    webview.settings["ALLOW_DOWNLOADS"] = False
    return webview, wf, edgechromium


class ManagedBrowser:
    def __init__(
        self,
        *,
        api_base: str,
        session_id: str,
        data_dir: Path,
        logger_: logging.Logger,
    ) -> None:
        self.api_base = api_base.rstrip("/")
        self.session_id = session_id
        self.data_dir = Path(data_dir)
        self.log = logger_
        self.tracking_dir = self.data_dir / "tracking"
        self.profile_dir = self.tracking_dir / "profile"
        self.adblock_dir = self.tracking_dir / "adblock"
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.adblock_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self._snapshots: dict[str, dict] = {}
        self._actions: list[dict] = []
        self._blocked = 0
        self._attached = False
        self._detached_pywebview = False
        self._core = None
        self._wv = None
        self._browser = None
        self._window = None
        self._frames: list = []
        self._permission_denied = None
        self._last_nav_seq = 0
        self._overlay_state = None
        self._top_href = ""
        self._top_doc_id = ""
        self._filters = adblock.load_filters(self.adblock_dir, download=False)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._pending_flush = False
        self._fatal: str | None = None
        self._client = None
        self._fullscreen = False

    # ------------------------------------------------------------- filters
    def _start_filter_refresh(self) -> None:
        def refresh() -> None:
            try:
                updated = adblock.load_filters(self.adblock_dir, download=True)
                with self._lock:
                    self._filters = updated
                self.log.info("Ad filter lists ready: %d domains", len(updated.domains))
            except Exception:
                self.log.exception("Could not refresh ad filter lists")

        threading.Thread(target=refresh, name="adblock-refresh", daemon=True).start()

    # ------------------------------------------------------------- webview
    def _attach(self) -> None:
        """Runs on the WinForms UI thread once WebView2 is ready."""

        if self._attached:
            return
        wv = self._wv
        if wv is None:
            return
        try:
            core = wv.CoreWebView2
        except Exception:
            core = None
        if core is None:
            return
        self._core = core
        self._attached = True
        self._detach_pywebview()
        try:
            from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext

            core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)
        except Exception:
            self.log.exception("Could not register web resource filter")
        try:
            core.WebResourceRequested += self._on_request
            core.WebMessageReceived += self._on_message
            core.NewWindowRequested += self._on_new_window
            try:
                from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState

                self._permission_denied = CoreWebView2PermissionState.Deny
                core.PermissionRequested += self._on_permission_requested
            except Exception:
                self.log.debug("Could not hook WebView2 permissions", exc_info=True)
            core.AddScriptToExecuteOnDocumentCreatedAsync(build_agent_js())
            # WebView2's document-created script injection is unreliable for
            # child iframes (cross-origin / script-created frames), so attach
            # the agent to each CoreWebView2Frame explicitly as well.  Player
            # embeds (e.g. kwik.cx) live in such frames.
            core.FrameCreated += self._on_frame_created
            core.NavigationStarting += self._on_navigation_starting
            try:
                core.NavigationCompleted += self._on_navigation_completed
            except Exception:
                pass
            try:
                core.WebResourceResponseReceived += self._on_response_received
            except Exception:
                pass
            core.Settings.AreDefaultContextMenusEnabled = False
            core.Settings.IsStatusBarEnabled = False
            core.Settings.AreDevToolsEnabled = bool(os.getenv("ANIME_TRACKER_TRACKING_DEVTOOLS") == "1")
            core.Settings.IsZoomControlEnabled = True
            core.Settings.AreBrowserAcceleratorKeysEnabled = False
        except Exception:
            self.log.exception("Could not configure managed WebView2")
        self.log.info("Managed WebView2 attached (session=%s)", self.session_id)

    def _detach_pywebview(self) -> None:
        """Remove pywebview's WebView2 event handlers (runs on the UI thread)."""

        wv = self._wv
        b = self._browser
        if wv is None or b is None:
            return
        try:
            wv.WebMessageReceived -= b.on_script_notify
        except Exception:
            pass
        try:
            core = self._core or wv.CoreWebView2
            if core is not None:
                core.NewWindowRequested -= b.on_new_window_request
        except Exception:
            pass
        self._detached_pywebview = True

    def _on_frame_created(self, _sender, args) -> None:
        try:
            frame = args.Frame
        except Exception:
            return
        if frame is None:
            return
        try:
            self._frames.append(frame)
            frame.WebMessageReceived += self._on_message
            try:
                frame.PermissionRequested += self._on_permission_requested
            except Exception:
                pass
            frame.DOMContentLoaded += lambda s, a: self._inject_frame_agent(s)
            frame.NavigationCompleted += lambda s, a: self._inject_frame_agent(s)
            frame.FrameCreated += self._on_frame_created
            if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
                self.log.info("Child frame created: %s", getattr(frame, "FrameId", "?"))
        except Exception:
            self.log.debug("Could not hook child frame", exc_info=True)

    def _inject_frame_agent(self, frame) -> None:
        try:
            frame.ExecuteScriptAsync(build_agent_js())
        except Exception:
            self.log.debug("Could not inject agent into child frame", exc_info=True)

    def _on_permission_requested(self, _sender, args) -> None:
        try:
            if self._permission_denied is not None:
                args.State = self._permission_denied
        except Exception:
            pass

    def _on_navigation_starting(self, _sender, args) -> None:
        try:
            uri = str(args.Uri)
        except Exception:
            return
        if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
            self.log.info(
                "Nav start: %s redirect=%s kind=%s",
                uri[:180],
                getattr(args, "IsRedirected", "?"),
                getattr(args, "NavigationKind", "?"),
            )
        host = (urlparse(uri).hostname or "").lower()
        if uri.startswith(("http://", "https://")) and not _allowed_host(host):
            # Keep the managed window on content/player hosts; block top-level
            # redirects (and ad iframes) to unrelated hosts.
            if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
                self.log.info("Blocked navigation: %s", uri[:180])
            args.Cancel = True
            return
        # A new document is loading; old DOM facts/videos are stale.
        with self._lock:
            self._snapshots.clear()

    def _on_navigation_completed(self, sender, args) -> None:
        self._wake.set()
        if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
            try:
                self.log.info(
                    "Nav done: ok=%s err=%s source=%s",
                    getattr(args, "IsSuccess", "?"),
                    getattr(args, "WebErrorStatus", "?"),
                    str(getattr(sender, "Source", "?"))[:180],
                )
            except Exception:
                pass

    def _on_response_received(self, _sender, args) -> None:
        if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") != "1":
            return
        try:
            req = args.Request
            resp = args.Response
            uri = str(req.Uri)
            ctx = str(getattr(args, "ResourceContext", ""))
            if "Document" not in ctx and "/play/" not in uri and "/anime/" not in uri:
                return
            def header(name: str) -> str:
                try:
                    if resp.Headers.Contains(name):
                        return str(resp.Headers.GetHeader(name))
                except Exception:
                    pass
                return ""

            self.log.info(
                "Response: %s status=%s ctx=%s ct=%s len=%s enc=%s cf=%s loc=%s",
                uri[:150],
                getattr(resp, "StatusCode", "?"),
                ctx,
                header("content-type")[:80],
                header("content-length"),
                header("content-encoding"),
                header("cf-mitigated")[:40],
                header("location")[:120],
            )
            if "/play/" in uri or "/anime/" in uri or "Document" in ctx:
                try:
                    from System import Action
                    from System.IO import Stream, StreamReader
                    from System.Threading.Tasks import Task

                    def read_body(task) -> None:
                        try:
                            stream = task.Result
                            text = ""
                            if stream is not None:
                                reader = StreamReader(stream)
                                text = str(reader.ReadToEnd())
                            self.log.info(
                                "Document body: %s len=%d head=%r",
                                uri[:150],
                                len(text),
                                text[:260],
                            )
                        except Exception as exc:
                            self.log.info("Document body read failed: %s", exc)

                    task = resp.GetContentAsync()
                    task.ContinueWith(Action[Task[Stream]](read_body))
                except Exception as exc:
                    self.log.info("Could not read document body: %s", exc)
        except Exception:
            pass

    def _on_new_window(self, _sender, args) -> None:
        try:
            args.Handled = True
            uri = str(args.Uri)
        except Exception:
            return
        host = (urlparse(uri).hostname or "").lower()
        if uri.startswith(("http://", "https://")) and _navigable_site_host(host):
            try:
                core = self._core or (self._wv.CoreWebView2 if self._wv is not None else None)
                if core is not None:
                    core.Navigate(uri)
                else:
                    self._navigate(uri)
            except Exception:
                self._navigate(uri)
        else:
            self.log.info("Blocked popup: %s", uri[:160])

    def _on_request(self, sender, args) -> None:
        try:
            uri = str(args.Request.Uri)
        except Exception:
            return
        if not uri.startswith(("http://", "https://")):
            return
        try:
            host = (urlparse(uri).hostname or "").lower()
        except Exception:
            return
        if not host or _allowed_host(host) or _asset_host(host):
            return
        try:
            context = str(args.ResourceContext)
        except Exception:
            context = ""
        with self._lock:
            filters = self._filters
        known_ad = bool(filters is not None and filters.is_blocked(uri))
        # Unknown third-party requests are blocked outright (ads rotate to
        # fresh domains faster than filter lists refresh).  Media, images and
        # fonts must pass because video CDNs and manga image CDNs live on
        # unrelated hosts; known ad/tracker domains are still blocked for
        # every resource type.
        passive = any(token in context for token in ("Media", "Image", "Font"))
        if passive and not known_ad:
            return
        if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
            reason = "ad filter" if known_ad else ("third-party " + (context or "request"))
            self.log.info("Blocked (%s): %s", reason, uri[:160])
        with self._lock:
            self._blocked += 1
        try:
            args.Response = self._core.Environment.CreateWebResourceResponse(
                None, 403, "Blocked", "Content-Type: text/plain"
            )
        except Exception:
            self.log.debug("Could not block %s", uri[:120], exc_info=True)

    def _on_message(self, _sender, args) -> None:
        try:
            raw = args.WebMessageAsJson
        except Exception:
            return
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            return
        if not isinstance(data, dict) or not data.get("at"):
            return
        kind = data.get("type")
        if kind == "log":
            self.log.info("Agent: %s", str(data.get("msg") or "")[:400])
            return
        if kind == "debug":
            if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
                self.log.info("Agent debug: %s", str(data.get("msg") or "")[:300])
            return
        if kind == "action":
            action = str(data.get("action") or "")
            if action:
                with self._lock:
                    self._actions.append({"action": action, "value": data.get("value")})
                self._wake.set()
            return
        if kind == "snapshot":
            if os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
                vids = data.get("videos") if isinstance(data.get("videos"), list) else []
                vid_text = ",".join(
                    f"{float(v.get('currentTime') or 0):.1f}/{float(v.get('duration') or 0):.1f}"
                    f"{'p' if v.get('paused') else 'r'}{'e' if v.get('ended') else ''}"
                    for v in vids
                    if isinstance(v, dict)
                )
                self.log.info(
                    "snapshot frame=%s top=%s href=%s title=%r videos=%d[%s] reader=%s facts=%s dbg=%s",
                    str(data.get("frameId") or "")[:12],
                    bool(data.get("top")),
                    str(data.get("href") or "")[:120],
                    str(data.get("title") or "")[:80],
                    len(vids),
                    vid_text,
                    json.dumps(data.get("reader") or {}),
                    ",".join(sorted((data.get("facts") or {}).keys())) if isinstance(data.get("facts"), dict) else "",
                    json.dumps(data.get("dbg") or {}),
                )
            frame_id = str(data.get("frameId") or "top")
            with self._lock:
                previous = self._snapshots.get(frame_id) or {}
                if "facts" in data:
                    facts = data.get("facts") if isinstance(data.get("facts"), dict) else {}
                else:
                    facts = previous.get("facts") if isinstance(previous.get("facts"), dict) else {}
                reader = data.get("reader") if isinstance(data.get("reader"), dict) else None
                snapshot = {
                    "frameId": frame_id,
                    "docId": str(data.get("docId") or ""),
                    "top": bool(data.get("top")),
                    "href": str(data.get("href") or ""),
                    "title": str(data.get("title") or ""),
                    "visibility": str(data.get("visibility") or "visible"),
                    "videos": data.get("videos") if isinstance(data.get("videos"), list) else [],
                    "reader": reader,
                    "facts": facts,
                    "ts": data.get("ts"),
                    "received": time.time(),
                }
                self._snapshots[frame_id] = snapshot
                if snapshot["top"] and (
                    snapshot["href"] != self._top_href or snapshot["docId"] != self._top_doc_id
                ):
                    self._top_href = snapshot["href"]
                    self._top_doc_id = snapshot["docId"]
                    # New top document: forget stale subframe snapshots.
                    for other in list(self._snapshots):
                        if other != frame_id:
                            self._snapshots.pop(other, None)
            self._wake.set()
            return

    def _current_snapshots(self) -> tuple[list[dict], int]:
        now = time.time()
        with self._lock:
            snaps = list(self._snapshots.values())
            blocked = self._blocked
        live = []
        for snap in snaps:
            if now - float(snap.get("received") or 0) > 4.5:
                continue
            live.append(
                {
                    "frameId": snap.get("frameId"),
                    "top": snap.get("top"),
                    "href": snap.get("href"),
                    "title": snap.get("title"),
                    "visibility": snap.get("visibility"),
                    "videos": snap.get("videos"),
                    "reader": snap.get("reader"),
                    "facts": snap.get("facts") or {},
                    "ts": snap.get("ts"),
                    "blockedCount": blocked,
                }
            )
        return live, blocked

    def _next_action(self) -> dict | None:
        with self._lock:
            if self._actions:
                return self._actions.pop(0)
        return None

    def _handle_local_action(self, action_payload: dict) -> None:
        """Handle window-only actions (fullscreen) without a backend round trip."""

        action = str(action_payload.get("action") or "")
        if action == "toggle_fullscreen":
            want = not self._fullscreen
        elif action == "exit_fullscreen":
            want = False
        else:
            return
        if want == self._fullscreen:
            return
        window = getattr(self, "_window", None)
        if window is None:
            return
        try:
            window.toggle_fullscreen()
            self._fullscreen = want
            self.log.info("Fullscreen %s", "enabled" if want else "disabled")
        except Exception:
            self.log.exception("Could not toggle fullscreen")

    # ------------------------------------------------------------- controls
    def _invoke(self, fn) -> None:
        from System import Action

        if self._wv is None:
            raise RuntimeError("WebView2 is not ready")
        self._wv.Invoke(Action(fn))

    def _navigate(self, url: str) -> None:
        def go() -> None:
            try:
                if self._core is not None:
                    self._core.Navigate(url)
            except Exception:
                self.log.exception("Navigate failed for %s", url[:160])

        try:
            self._invoke(go)
        except Exception:
            self.log.exception("Could not schedule navigation")

    def _evaluate(self, script: str):
        try:
            if self._window is not None:
                return self._window.evaluate_js(script)
        except Exception:
            pass
        return None

    def _push_overlay(self, overlay) -> None:
        if overlay is None:
            key = None
        else:
            try:
                key = json.dumps(overlay, sort_keys=True)
            except Exception:
                key = None
        with self._lock:
            state = (key, self._top_href, self._top_doc_id)
            if state == self._overlay_state:
                return
        payload_js = "null" if overlay is None else json.dumps(overlay)
        applied = self._evaluate(
            "(function(){try{if(typeof window.__atSetOverlay==='function'){window.__atSetOverlay("
            + payload_js
            + ");return true;}}catch(e){}return false;})()"
        )
        # Only remember the overlay as shown once the page agent confirmed it;
        # a push racing with navigation is retried on the next observe tick.
        if applied:
            with self._lock:
                self._overlay_state = state

    # ------------------------------------------------------------- worker
    def _post(self, payload: dict) -> dict | None:
        import httpx

        if self._client is None:
            self._client = httpx.Client(timeout=6.0)
        try:
            response = self._client.post(
                self.api_base + "/api/tracking/browser/observe",
                json={"session_id": self.session_id, **payload},
            )
            if response.status_code != 200:
                self.log.warning("Observe failed: HTTP %s %s", response.status_code, response.text[:200])
                return None
            return response.json()
        except Exception as exc:
            self.log.debug("Observe request failed: %s", exc)
            return None

    def worker(self, window) -> None:
        """pywebview worker thread: control loop for the managed window."""

        import webview.platforms.winforms as wf

        self._window = window
        self._start_filter_refresh()
        try:
            # Wait for pywebview's BrowserView / EdgeChrome to exist.
            browser = None
            deadline = time.time() + 15.0
            while time.time() < deadline and not self._stop.is_set():
                try:
                    view = wf.BrowserView.instances.get(window.uid)
                    if view is not None and getattr(view, "browser", None) is not None:
                        browser = view.browser
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            if browser is None:
                raise RuntimeError("WebView2 window did not initialize.")
            self._browser = browser
            self._wv = browser.webview

            # Attach once WebView2 finishes initializing.
            attach_deadline = time.time() + 20.0
            while time.time() < attach_deadline and not self._attached and not self._stop.is_set():
                try:
                    self._invoke(self._attach)
                except Exception as exc:
                    self.log.debug("Attach invoke failed: %s", exc)
                if self._attached:
                    break
                time.sleep(0.1)
            if not self._attached:
                raise RuntimeError("Microsoft Edge WebView2 did not become ready.")

            # pywebview's WebView2-ready callback may run just after our first
            # attach and re-subscribe its own handlers; detach once more once
            # it has had time to run, without stalling the first navigation.
            redetach_at = time.time() + 1.0
            redetached = False

            failures = 0
            last_observe = 0.0
            last_blocked = -1
            while not self._stop.is_set():
                if _window_closed(window):
                    break
                now = time.time()
                if not redetached and now >= redetach_at:
                    redetached = True
                    try:
                        self._invoke(self._detach_pywebview)
                    except Exception:
                        pass
                if self._wake.is_set():
                    self._wake.clear()
                    self._pending_flush = True
                with self._lock:
                    has_actions = bool(self._actions)
                    blocked = self._blocked
                # Post promptly when a page reports new facts/actions, rate
                # limited so bursts of frame snapshots coalesce into one call.
                due = (
                    has_actions
                    or (now - last_observe >= 0.75)
                    or (blocked != last_blocked)
                    or (self._pending_flush and now - last_observe >= 0.15)
                )
                if due:
                    self._pending_flush = False
                    action_payload = self._next_action()
                    if action_payload and str(action_payload.get("action") or "") in _LOCAL_ACTIONS:
                        self._handle_local_action(action_payload)
                        action_payload = None
                    snapshots, blocked_now = self._current_snapshots()
                    last_observe = time.time()
                    last_blocked = blocked_now
                    payload = {"session_id": self.session_id, "snapshots": snapshots, "blockedCount": blocked_now}
                    if action_payload:
                        payload["action"] = action_payload
                    result = self._post(payload)
                    if result is None:
                        failures += 1
                        if failures >= 12:
                            self._fatal = "Lost connection to Anime Tracker."
                            break
                    else:
                        failures = 0
                        if result.get("stop"):
                            break
                        nav = result.get("navigate")
                        if isinstance(nav, dict):
                            try:
                                seq = int(nav.get("seq") or 0)
                            except Exception:
                                seq = 0
                            url = str(nav.get("url") or "")
                            if seq > self._last_nav_seq and url:
                                self._last_nav_seq = seq
                                self._navigate(url)
                        self._push_overlay(result.get("overlay"))
                self._wake.wait(0.05 if self._pending_flush else 0.12)
        except Exception as exc:
            self._fatal = str(exc)
            self.log.exception("Managed browser failed")
        finally:
            if self._fatal:
                # Tell the backend why the window closed (best effort).
                try:
                    self._post({"fatal": self._fatal, "snapshots": []})
                except Exception:
                    pass
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
            try:
                if not _window_closed(window):
                    window.destroy()
            except Exception:
                pass


def _window_closed(window) -> bool:
    try:
        events = getattr(window, "events", None)
        closed = getattr(events, "closed", None) if events is not None else None
        if closed is not None and hasattr(closed, "is_set"):
            return bool(closed.is_set())
    except Exception:
        pass
    return False


def _setup_logging(data_dir: Path) -> logging.Logger:
    log = logging.getLogger("anime_tracker.tracking_browser")
    log.setLevel(logging.INFO)
    if not log.handlers:
        try:
            logs_dir = Path(data_dir) / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(logs_dir / "tracking-browser.log", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
            log.addHandler(handler)
        except Exception:
            pass
        if sys.stderr is not None and os.getenv("ANIME_TRACKER_TRACKING_DEBUG") == "1":
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            log.addHandler(handler)
    return log


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tracking-browser")
    parser.add_argument("--api", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--data-dir", default="")
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir) if args.data_dir else config.data_dir()
    log = _setup_logging(data_dir)

    if sys.platform != "win32":
        log.error("Managed tracking browser is only supported on Windows.")
        return 2

    try:
        webview, _wf, _edge = _configure_pywebview()
    except Exception as exc:
        log.exception("Could not load pywebview/WebView2")
        _report_fatal(args.api, args.session, f"Managed browser could not start: {exc}", log)
        return 1

    browser = ManagedBrowser(
        api_base=args.api,
        session_id=args.session,
        data_dir=data_dir,
        logger_=log,
    )
    try:
        window = webview.create_window(
            WINDOW_TITLE,
            html=(
                "<!doctype html><html><head><meta charset='utf-8'><title>Anime Tracker</title></head>"
                "<body style='margin:0;display:flex;align-items:center;justify-content:center;height:100vh;"
                "background:#f4efe4;color:#172018;font-family:system-ui,Segoe UI,sans-serif;'>"
                "<div style='text-align:center'><div style='font-size:12px;font-weight:800;letter-spacing:.14em;"
                "text-transform:uppercase;color:#6d28d9;margin-bottom:8px'>Anime Tracker</div>"
                "<div style='font-size:18px;font-weight:800'>Opening managed browser...</div></div>"
                "</body></html>"
            ),
            width=1180,
            height=820,
            min_size=(860, 560),
            background_color="#f4efe4",
            text_select=True,
            confirm_close=False,
        )
        webview.start(
            browser.worker,
            window,
            gui="edgechromium",
            private_mode=False,
            storage_path=str(browser.profile_dir),
            debug=False,
        )
    except Exception as exc:
        log.exception("Managed browser crashed")
        _report_fatal(args.api, args.session, f"Managed browser failed: {exc}", log)
        return 1
    return 0


def _report_fatal(api_base: str, session_id: str, message: str, log: logging.Logger) -> None:
    try:
        import httpx

        httpx.post(
            api_base.rstrip("/") + "/api/tracking/browser/observe",
            json={"session_id": session_id, "fatal": message, "snapshots": []},
            timeout=5.0,
        )
    except Exception:
        log.debug("Could not report fatal error to backend", exc_info=True)


if __name__ == "__main__":
    raise SystemExit(main())
