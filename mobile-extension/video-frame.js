/* Reports <video> state from every frame (including cross-origin players).
 * The background script validates that the top-level tab is AnimePahe before
 * accepting a report, so this lightweight script stays inert elsewhere.
 */
(() => {
  if (window.__atVideoFrameLoaded) return;
  window.__atVideoFrameLoaded = true;

  // Lets the background page reject reports from a previous page's player
  // frame after the top-level tab has navigated to a new episode.
  const frameStartedAt = Date.now();
  const HEARTBEAT_MS = 2500;
  const MIN_GAP_MS = 900;
  const COMPLETION_RATIO = 0.9;
  const EVENTS = ['loadedmetadata', 'play', 'playing', 'pause', 'ended', 'seeked'];

  function collect() {
    const out = [];
    let vids = [];
    try { vids = Array.from(document.querySelectorAll('video')); } catch (e) { vids = []; }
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
  }

  function nearEnd(videos) {
    for (const v of videos) {
      if (v.ended) return true;
      if (v.duration > 0 && v.currentTime >= v.duration * COMPLETION_RATIO) return true;
    }
    return false;
  }

  let lastSent = 0;
  let lastReason = 'init';
  let reportedNearEnd = false;
  let timer = null;
  let observer = null;
  let scanTimer = null;
  let forceTimer = null;
  let stopped = false;
  let checked = false;

  function stop() {
    stopped = true;
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    if (scanTimer) {
      clearTimeout(scanTimer);
      scanTimer = null;
    }
    if (forceTimer) {
      clearTimeout(forceTimer);
      forceTimer = null;
    }
    if (observer) {
      try { observer.disconnect(); } catch (e) {}
      observer = null;
    }
  }

  function report(force, reason) {
    if (stopped) return;
    const videos = collect();
    if (!videos.length && checked) return;
    const now = Date.now();
    if (!force && now - lastSent < MIN_GAP_MS) return;
    if (force && now - lastSent < 60) {
      if (!forceTimer) {
        forceTimer = setTimeout(() => {
          forceTimer = null;
          report(true, reason);
        }, 60);
      }
      return;
    }
    lastSent = now;
    lastReason = reason || lastReason;
    checked = true;
    try {
      const message = { type: 'video', href: location.href, videos, startedAt: frameStartedAt };
      const result = browser.runtime.sendMessage(message);
      if (result && typeof result.then === 'function') {
        result.then((response) => {
          if (response && response.stop) stop();
        }).catch(() => {});
      }
    } catch (e) {}
  }

  function hookVideos() {
    if (stopped) return false;
    let videos = [];
    try { videos = Array.from(document.querySelectorAll('video')); } catch (e) { videos = []; }
    let changed = false;
    for (const v of videos) {
      if (v.__atVideoHooked) continue;
      v.__atVideoHooked = true;
      changed = true;
      for (const evt of EVENTS) {
        try { v.addEventListener(evt, () => report(true, evt), { passive: true }); } catch (e) {}
      }
    }
    return changed;
  }

  function scheduleScan() {
    if (stopped || scanTimer) return;
    scanTimer = setTimeout(() => {
      scanTimer = null;
      if (stopped) return;
      if (hookVideos()) report(true, 'attach');
    }, 120);
  }

  if (hookVideos()) report(true, 'attach');
  try {
    observer = new MutationObserver(scheduleScan);
    if (document.documentElement) {
      observer.observe(document.documentElement, { childList: true, subtree: true });
    }
  } catch (e) {}
  timer = setInterval(() => {
    if (stopped) return;
    if (hookVideos()) {
      report(true, 'attach');
      return;
    }
    const videos = collect();
    if (!videos.length) return;
    const endedNow = nearEnd(videos);
    if (endedNow && !reportedNearEnd) {
      // Mark completion promptly instead of waiting for the next heartbeat.
      reportedNearEnd = true;
      report(true, 'near-end');
      return;
    }
    if (!endedNow) reportedNearEnd = false;
    if (Date.now() - lastSent >= HEARTBEAT_MS) report(false, 'heartbeat');
  }, 1000);
  // One initial report even when this frame has no video yet: the background
  // page answers with stop=true on non-AnimePahe tabs, so unrelated sites are
  // left alone after a single message instead of being polled forever.
  if (!stopped && !checked) report(true, 'init');
  window.addEventListener('pagehide', stop, { once: true });
})();
