export function cn(...values) {
  return values.filter(Boolean).join(' ')
}

export const UNIT_LABELS = {
  ANIME: { short: 'Ep', shortLower: 'ep', plural: 'eps', long: 'episodes' },
  MANGA: { short: 'Ch', shortLower: 'ch', plural: 'chs', long: 'chapters' },
}

export const STATUS_META = {
  RELEASING: { label: 'Releasing', className: 'bg-sky-500/10 text-sky-800 border border-sky-700/25' },
  FINISHED: { label: 'Finished', className: 'bg-emerald-600/10 text-emerald-800 border border-emerald-700/25' },
  NOT_YET_RELEASED: {
    label: 'Not yet released',
    className: 'bg-amber-500/15 text-amber-900 border border-amber-700/30',
  },
  HIATUS: { label: 'On hiatus', className: 'bg-orange-500/10 text-orange-800 border border-orange-700/25' },
  CANCELLED: { label: 'Cancelled', className: 'bg-rose-500/10 text-rose-800 border border-rose-700/25' },
}

export const MEDIA_META = {
  ANIME: { label: 'Anime', className: 'bg-brand-500/10 text-brand-800 border border-brand-600/30' },
  MANGA: { label: 'Manga', className: 'bg-indigo-500/10 text-indigo-800 border border-indigo-600/25' },
}

export function statusLabel(status) {
  return STATUS_META[status]?.label || status || 'Unknown'
}

export function statusClass(status) {
  return STATUS_META[status]?.className || 'bg-ink/[0.06] text-ink-700 border border-ink/15'
}

export function mediaLabel(mediaType) {
  return MEDIA_META[mediaType]?.label || mediaType || ''
}

export function mediaClass(mediaType) {
  return MEDIA_META[mediaType]?.className || 'bg-ink/[0.06] text-ink-700 border border-ink/15'
}

export function formatLabel(format) {
  if (!format) return ''
  const map = {
    TV: 'TV',
    TV_SHORT: 'TV Short',
    MOVIE: 'Movie',
    OVA: 'OVA',
    ONA: 'ONA',
    SPECIAL: 'Special',
    MANGA: 'Manga',
    NOVEL: 'Novel',
    ONE_SHOT: 'One-shot',
    MUSIC: 'Music',
  }
  return map[format] || format.replaceAll('_', ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase())
}

export function progressLabel(entry) {
  const units = UNIT_LABELS[entry.media_type] || UNIT_LABELS.ANIME
  const progress = Number(entry.progress || 0)
  if (entry.total_units != null) return `${units.short} ${progress} / ${entry.total_units}`
  if (entry.latest_aired_unit != null) return `${units.short} ${progress} / ${entry.latest_aired_unit} aired`
  return `${units.short} ${progress}`
}

export function unitCount(type, count) {
  if (count == null) return ''
  const units = UNIT_LABELS[type] || UNIT_LABELS.ANIME
  return `${units.long}`
}

export function unitsSummary(type, count) {
  if (count == null) return ''
  const units = UNIT_LABELS[type] || UNIT_LABELS.ANIME
  return `${count} ${count === 1 ? units.long.replace(/s$/, '') : units.long}`
}

export function isMoviePart(part) {
  return part?.format === 'MOVIE'
}

export function isSpecialPart(part) {
  return part?.format === 'SPECIAL'
}

export function groupCounts(parts) {
  const list = Array.isArray(parts) ? parts : []
  const movies = list.filter((part) => isMoviePart(part)).length
  const specials = list.filter((part) => isSpecialPart(part)).length
  return { total: list.length, seasons: list.length - movies - specials, movies, specials }
}

function countLabel(count, singular) {
  return `${count} ${count === 1 ? singular : `${singular}s`}`
}

export function groupLabel(parts, fallbackCount = 0) {
  const counts = groupCounts(parts)
  const total = counts.total || Number(fallbackCount) || 0
  if (total < 2) return ''
  if (!counts.total) return `${total} seasons`
  const segments = []
  if (counts.seasons) segments.push(countLabel(counts.seasons, 'season'))
  if (counts.movies) segments.push(countLabel(counts.movies, 'movie'))
  if (counts.specials) segments.push(countLabel(counts.specials, 'special'))
  return segments.join(' · ')
}

export function partKindLabel(part, index, parts) {
  if (isMoviePart(part)) return 'Movie'
  const list = Array.isArray(parts) ? parts : []
  if (isSpecialPart(part)) {
    const totalSpecials = list.filter((item) => isSpecialPart(item)).length
    if (totalSpecials <= 1) return 'Special'
    const specialNumber = list
      .slice(0, index + 1)
      .filter((item) => isSpecialPart(item)).length
    return `Special ${specialNumber || 1}`
  }
  const seasonNumber = list
    .slice(0, index + 1)
    .filter((item) => !isMoviePart(item) && !isSpecialPart(item)).length
  return `Season ${seasonNumber || index + 1}`
}

export function computeBehind(entry) {
  if (entry.latest_aired_unit == null) return 0
  return Math.max(0, Number(entry.latest_aired_unit) - Number(entry.progress || 0))
}

export function nextAiringInfo(entry, nowMs = Date.now()) {
  if (entry.media_type !== 'ANIME' || entry.next_airing_at == null) return null
  const airingMs = Number(entry.next_airing_at) * 1000
  if (!Number.isFinite(airingMs)) return null
  const diff = airingMs - nowMs
  const ep = entry.next_airing_episode != null ? `Ep ${entry.next_airing_episode}` : 'Next ep'
  if (diff > 0) {
    return {
      tone: diff < 24 * 3600 * 1000 ? 'soon' : 'normal',
      label: `${ep} in ${formatCountdown(diff)}`,
      detail: `Airs ${formatUnixDate(entry.next_airing_at)}`,
    }
  }
  if (diff > -2 * 3600 * 1000) {
    return { tone: 'now', label: `${ep} airing now`, detail: `Aired ${formatUnixDate(entry.next_airing_at)}` }
  }
  return null
}

export function formatCountdown(ms) {
  const totalMinutes = Math.max(0, Math.floor(ms / 60000))
  const days = Math.floor(totalMinutes / (60 * 24))
  const hours = Math.floor((totalMinutes % (60 * 24)) / 60)
  const minutes = totalMinutes % 60
  if (days > 0) return `${days}d ${hours}h`
  if (hours > 0) return `${hours}h ${minutes}m`
  return `${Math.max(1, minutes)}m`
}

export function formatUnixDate(unixSeconds) {
  if (unixSeconds == null) return ''
  return new Date(Number(unixSeconds) * 1000).toLocaleString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

export function formatUnixDateShort(unixSeconds) {
  if (unixSeconds == null) return ''
  return new Date(Number(unixSeconds) * 1000).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

export function formatIso(iso, options = {}) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    ...options,
  })
}

export function formatIsoDate(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

export function formatChatTime(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const now = new Date()
  const sameDay = date.toDateString() === now.toDateString()
  return sameDay
    ? date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
    : date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export function relativeTime(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const diff = date.getTime() - Date.now()
  const abs = Math.abs(diff)
  const formatter = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
  if (abs < 60_000) return 'just now'
  if (abs < 3_600_000) return formatter.format(Math.round(diff / 60_000), 'minute')
  if (abs < 86_400_000) return formatter.format(Math.round(diff / 3_600_000), 'hour')
  if (abs < 2_592_000_000) return formatter.format(Math.round(diff / 86_400_000), 'day')
  return formatIsoDate(iso)
}

export function clampInt(value, min, max) {
  const parsed = Number.parseInt(value, 10)
  if (!Number.isFinite(parsed)) return min
  return Math.min(max ?? Number.MAX_SAFE_INTEGER, Math.max(min, parsed))
}

export function formatCompact(value) {
  if (value == null) return ''
  try {
    return new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(value)
  } catch {
    return String(value)
  }
}

export function truncate(text, length = 180) {
  const value = String(text || '').trim()
  if (value.length <= length) return value
  return `${value.slice(0, length - 1).trimEnd()}…`
}
