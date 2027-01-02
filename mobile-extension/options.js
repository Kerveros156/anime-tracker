const $ = (id) => document.getElementById(id);

function setMessage(text, kind) {
  const el = $('pairMessage');
  el.textContent = text || '';
  el.className = 'message' + (kind ? ' ' + kind : '');
}

function formatTime(value) {
  if (!value) return '';
  try { return new Date(value).toLocaleString(); } catch (e) { return String(value); }
}

async function refreshStatus() {
  let result = null;
  try {
    result = await browser.runtime.sendMessage({ type: 'getStatus' });
  } catch (e) {
    result = { ok: false, error: String(e) };
  }
  const status = result && result.ok ? result.status : null;
  const dot = $('statusDot');
  if (!status) {
    dot.className = 'dot off';
    $('statusTitle').textContent = 'Background page not ready';
    $('statusText').textContent = (result && result.error) || 'Reload the extension.';
    return;
  }
  const paired = !!status.paired;
  $('unpairBtn').hidden = !paired;
  if (paired) {
    dot.className = 'dot ' + (status.lastError ? '' : 'ok');
    $('statusTitle').textContent = 'Paired' + (status.deviceName ? ' as ' + status.deviceName : '');
    $('statusText').textContent = status.lastError
      ? status.lastError
      : (status.queueLength > 0 ? 'Connected. Waiting to send queued page updates…' : 'Connected to your desktop app.');
    $('statusMeta').hidden = false;
    $('statusMeta').innerHTML = '';
    const rows = [
      ['Version', status.extensionVersion || ''],
      ['Server', status.serverUrl],
      ['Device ID', status.deviceId],
      ['Queued', String(status.queueLength || 0)],
      ['Paired', formatTime(status.pairedAt)],
    ];
    for (const [label, value] of rows) {
      if (!value) continue;
      const dt = document.createElement('dt');
      dt.textContent = label;
      const dd = document.createElement('dd');
      dd.textContent = value;
      $('statusMeta').append(dt, dd);
    }
    if (status.serverUrl) $('serverUrl').value = status.serverUrl;
    if (status.deviceName) $('deviceName').value = status.deviceName;
  } else {
    dot.className = '';
    $('statusTitle').textContent = 'Not paired';
    $('statusText').textContent = 'Enter the desktop server URL and a pairing code to connect.';
    $('statusMeta').hidden = true;
  }
}

$('pairForm').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const btn = $('pairBtn');
  if (btn.disabled) return;
  btn.disabled = true;
  setMessage('Pairing…', '');
  try {
    const result = await browser.runtime.sendMessage({
      type: 'pair',
      serverUrl: $('serverUrl').value.trim(),
      code: $('code').value.trim(),
      deviceName: $('deviceName').value.trim(),
    });
    if (result && result.ok) {
      setMessage('Paired. You can now browse AnimePahe and WeebCentral in Firefox.', 'ok');
      $('code').value = '';
      await refreshStatus();
    } else {
      setMessage((result && result.error) || 'Could not pair.', 'error');
    }
  } catch (e) {
    setMessage('Could not pair: ' + (e && e.message ? e.message : e), 'error');
  } finally {
    btn.disabled = false;
  }
});

$('testBtn').addEventListener('click', async () => {
  const btn = $('testBtn');
  btn.disabled = true;
  setMessage('Testing connection…', '');
  try {
    const result = await browser.runtime.sendMessage({ type: 'testConnection' });
    if (result && result.ok) {
      const health = result.health || {};
      if (result.authenticated) {
        setMessage('Connection OK — paired with ' + ((result.device && result.device.name) || 'desktop') + '.', 'ok');
      } else {
        setMessage('Server reachable (Anime Tracker ' + (health.version || '') + '), but this phone is not paired yet.', '');
      }
    } else {
      setMessage((result && result.error) || 'Could not reach the desktop app.', 'error');
    }
  } catch (e) {
    setMessage('Could not test the connection.', 'error');
  } finally {
    btn.disabled = false;
  }
});

$('checkUpdatesBtn').addEventListener('click', async () => {
  const btn = $('checkUpdatesBtn');
  if (btn.disabled) return;
  btn.disabled = true;
  setMessage('Checking for extension updates?', '');
  try {
    const response = await browser.runtime.sendMessage({ type: 'checkUpdates' });
    if (!response || !response.ok) {
      setMessage((response && response.error) || 'Could not check for updates.', 'error');
    } else {
      const info = response.result || {};
      const current = response.version || '';
      if (info.status === 'update_available') {
        setMessage('Update ' + (info.version || '') + ' found. Firefox will install it and reload the extension shortly.', 'ok');
      } else if (info.status === 'no_update') {
        setMessage('You already have the latest version' + (current ? ' (' + current + ')' : '') + '.', '');
      } else if (info.status === 'throttled') {
        setMessage('Firefox checked recently. Try again later or restart the browser.', '');
      } else if (info.status === 'not_supported') {
        setMessage('This browser build cannot check for extension updates automatically.', 'error');
      } else {
        setMessage('Update check finished: ' + (info.status || 'unknown') + '.', '');
      }
    }
  } catch (e) {
    setMessage('Could not check for updates.', 'error');
  } finally {
    btn.disabled = false;
    refreshStatus();
  }
});

$('unpairBtn').addEventListener('click', async () => {
  if (!window.confirm('Unpair this phone from Anime Tracker? Queued updates will be cleared. You can pair again with a new code.')) return;
  try {
    await browser.runtime.sendMessage({ type: 'unpair' });
  } catch (e) {}
  setMessage('This phone was unpaired. You can also revoke it from Anime Tracker Settings on the desktop.', '');
  await refreshStatus();
});

refreshStatus();
setInterval(refreshStatus, 4000);
