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

  let lastSent = 0;
  let timer = null;
  let observer = null;
  let stopped = false;
  let checked = false;

  function stop() {
    stopped = true;
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    if (observer) {
      try { observer.disconnect(); } catch (e) {}
      observer = null;
    }
  }

  function report(force) {
    if (stopped) return;
    const videos = collect();
    if (!videos.length && checked) return;
    const now = Date.now();
    if (!force && now - lastSent < 750) return;
    lastSent = now;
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

  function attach() {
    if (stopped) return;
    const videos = Array.from(document.querySelectorAll('video'));
    for (const v of videos) {
      if (v.__atVideoHooked) continue;
      v.__atVideoHooked = true;
      for (const evt of ['loadedmetadata', 'play', 'playing', 'pause', 'ended', 'seeked']) {
        try { v.addEventListener(evt, () => report(true), { passive: true }); } catch (e) {}
      }
    }
    if (videos.length) report(true);
  }

  attach();
  try {
    observer = new MutationObserver(() => attach());
    if (document.documentElement) {
      observer.observe(document.documentElement, { childList: true, subtree: true });
    }
  } catch (e) {}
  timer = setInterval(() => {
    if (stopped) return;
    attach();
    report(false);
  }, 900);
  // One initial report even when this frame has no video yet: the background
  // page answers with stop=true on non-AnimePahe tabs, so unrelated sites are
  // left alone after a single message instead of being polled forever.
  if (!stopped && !checked) report(true);
  window.addEventListener('pagehide', stop, { once: true });
})();
