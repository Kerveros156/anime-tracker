const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

function friendlyNetworkError() {
  const error = new Error(
    "Can't reach the local Anime Tracker service. Try closing and reopening the app, then try again.",
  )
  error.code = 'backend_offline'
  return error
}

async function parseError(response) {
  let body = null
  try {
    body = await response.json()
  } catch {
    // ignore non-JSON error bodies
  }
  const detail = body?.detail
  let message = ''
  let code = ''
  let entryId = null
  if (typeof detail === 'string') {
    message = detail
  } else if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    message = detail.message || detail.error || ''
    code = detail.code || ''
    entryId = detail.entry_id ?? null
  } else if (Array.isArray(detail)) {
    const first = detail[0]
    const loc = Array.isArray(first?.loc) ? first.loc.filter((p) => p !== 'body').join('.') : ''
    message = first?.msg || ''
    if (message.startsWith('Value error, ')) message = message.slice('Value error, '.length)
    if (loc) message = `${loc}: ${message}`
  }
  if (!message) message = body?.error || body?.message || `Request failed (HTTP ${response.status})`
  const error = new Error(message)
  error.status = response.status
  error.code = code || 'request_failed'
  error.entryId = entryId
  return error
}

async function request(path, options = {}) {
  const { method = 'GET', body, signal, headers } = options
  let response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      signal,
      headers: {
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(headers || {}),
      },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    })
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw friendlyNetworkError()
  }
  if (!response.ok) throw await parseError(response)
  if (response.status === 204) return null
  return response.json()
}

export async function streamNdjson(path, { body, signal, onEvent }) {
  let response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      signal,
      headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson' },
      body: JSON.stringify(body),
    })
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw friendlyNetworkError()
  }
  if (!response.ok) throw await parseError(response)
  if (!response.body) throw new Error('Streaming is not supported by this browser.')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  const dispatchLine = (line) => {
    const trimmed = line.trim()
    if (!trimmed) return
    let event
    try {
      event = JSON.parse(trimmed)
    } catch {
      return
    }
    onEvent(event)
  }

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let newlineIndex = buffer.indexOf('\n')
      while (newlineIndex !== -1) {
        const line = buffer.slice(0, newlineIndex)
        buffer = buffer.slice(newlineIndex + 1)
        dispatchLine(line)
        newlineIndex = buffer.indexOf('\n')
      }
    }
    buffer += decoder.decode()
    if (buffer.trim()) dispatchLine(buffer)
  } finally {
    try {
      reader.releaseLock()
    } catch {
      // stream already closed
    }
  }
}

export const api = {
  health: () => request('/api/health'),
  stats: () => request('/api/stats'),

  getSettings: () => request('/api/settings'),
  updateSettings: (updates) => request('/api/settings', { method: 'PUT', body: updates }),

  getOllamaTags: (signal) => request('/api/ollama/tags', { signal }),
  getOllamaPs: (signal) => request('/api/ollama/ps', { signal }),
  startOllama: () => request('/api/ollama/start', { method: 'POST' }),
  switchModel: (model) => request('/api/ollama/switch', { method: 'POST', body: { model } }),
  unloadModel: (model) => request('/api/ollama/unload', { method: 'POST', body: { model } }),

  getModelsCatalog: (signal) => request('/api/models/catalog', { signal }),
  pullModel: ({ model, signal, onEvent }) =>
    streamNdjson('/api/models/pull', { body: { model }, signal, onEvent }),
  completeOnboarding: (payload = {}) =>
    request('/api/onboarding/complete', { method: 'POST', body: payload }),

  checkUpdates: (force = false) => request(`/api/updates/check${force ? '?force=true' : ''}`),
  dismissUpdate: (version) => request('/api/updates/dismiss', { method: 'POST', body: { version } }),
  installUpdate: ({ version, signal, onEvent }) =>
    streamNdjson('/api/updates/install', {
      body: version ? { version } : {},
      signal,
      onEvent,
    }),

  searchAniList: ({ query, mediaType, genre, excludeGenre, page = 1, perPage = 10, signal }) => {
    const params = new URLSearchParams()
    if (query) params.set('query', query)
    if (mediaType) params.set('media_type', mediaType)
    if (genre) params.set('genre', genre)
    if (excludeGenre) params.set('exclude_genre', excludeGenre)
    params.set('page', String(page))
    params.set('per_page', String(perPage))
    return request(`/api/anilist/search?${params.toString()}`, { signal })
  },

  getTrackingStatus: (signal) => request('/api/tracking/status', { signal }),
  setTrackingFeature: (action) =>
    request('/api/tracking/feature', { method: 'POST', body: { action } }),
  openTracking: (entryId) =>
    request('/api/tracking/open', { method: 'POST', body: { entry_id: entryId } }),
  closeTracking: () => request('/api/tracking/close', { method: 'POST' }),
  linkTracking: (payload) => request('/api/tracking/link', { method: 'POST', body: payload }),
  unlinkTracking: (entryId) => request(`/api/tracking/link/${entryId}`, { method: 'DELETE' }),
  undoTrackingEvent: (eventId) =>
    request(`/api/tracking/events/${eventId}/undo`, { method: 'POST' }),
  getMobileTrackingStatus: (signal) => request('/api/tracking/mobile', { signal }),
  setMobileTrackingEnabled: (enabled) =>
    request('/api/tracking/mobile/feature', {
      method: 'POST',
      body: { action: enabled ? 'enable' : 'disable' },
    }),
  createMobilePairing: () => request('/api/tracking/mobile/pairing', { method: 'POST' }),
  revokeMobileDevice: (deviceId) =>
    request(`/api/tracking/mobile/devices/${encodeURIComponent(deviceId)}`, { method: 'DELETE' }),

  listEntries: (signal) => request('/api/entries', { signal }),
  listStatus: (signal) => request('/api/status', { signal }),
  addEntry: (payload) => request('/api/entries', { method: 'POST', body: payload }),
  updateEntry: (id, updates) => request(`/api/entries/${id}`, { method: 'PATCH', body: updates }),
  deleteEntry: (id) => request(`/api/entries/${id}`, { method: 'DELETE' }),

  syncAniList: () => request('/api/sync/anilist', { method: 'POST' }),

  getChatMessages: (signal) => request('/api/chat/messages', { signal }),
  clearChatMessages: () => request('/api/chat/messages', { method: 'DELETE' }),

  getRecommendations: (signal) => request('/api/recommendations', { signal }),

  exportData: async () => {
    let response
    try {
      response = await fetch(`${API_BASE}/api/export`)
    } catch {
      throw friendlyNetworkError()
    }
    if (!response.ok) throw await parseError(response)
    const disposition = response.headers.get('Content-Disposition') || ''
    const match = /filename="?([^";]+)"?/i.exec(disposition)
    const blob = await response.blob()
    return { blob, filename: match?.[1] || 'anime-tracker-backup.json' }
  },
}
