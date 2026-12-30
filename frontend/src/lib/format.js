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

export const CATEGORY_META = {
  NON_ROMANCE: {
    label: 'General',
    className: 'bg-ink/[0.06] text-ink-700 border border-ink/15',
  },
  ROMANCE: {
    label: 'Romance',
    className: 'bg-rose-500/10 text-rose-800 border border-rose-600/25',
  },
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

export function categoryLabel(category) {
  return CATEGORY_META[category]?.label || MEDIA_META[category]?.label || category || ''
}

export function categoryClass(category) {
  return CATEGORY_META[category]?.className || 'bg-ink/[0.06] text-ink-700 border border-ink/15'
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
  if (entry.latest_aired_unit != null) return `${units.short} ${progress} / ${entry.latest_aired_unit} ${entry.media_type === 'MANGA' ? 'released' : 'aired'}`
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

const RELEASE_DAY_MS = 24 * 3600 * 1000

function releaseFallbackLabel(format) {
  const value = String(format || '').toUpperCase()
  if (value === 'MOVIE') return 'Movie'
  if (value === 'SPECIAL') return 'Special'
  if (value === 'TV' || value === 'TV_SHORT') return 'Season 1'
  return value ? formatLabel(value) : ''
}

export function formatReleaseDistance(ms) {
  if (!Number.isFinite(ms) || ms <= 0) return ''
  if (ms < RELEASE_DAY_MS) {
    const hours = Math.floor(ms / 3600000)
    const minutes = Math.floor((ms % 3600000) / 60000)
    if (hours > 0) return `in ${hours}h ${minutes}m`
    return `in ${Math.max(1, minutes)}m`
  }
  const days = Math.floor(ms / RELEASE_DAY_MS)
  if (days < 14) return `in ${days} ${days === 1 ? 'day' : 'days'}`
  if (days < 45) {
    const weeks = Math.round(days / 7)
    return `in ${weeks} ${weeks === 1 ? 'week' : 'weeks'}`
  }
  if (days < 365) {
    const months = Math.max(1, Math.round(days / 30.44))
    if (months >= 12) return 'in 1 year'
    return `in ${months} ${months === 1 ? 'month' : 'months'}`
  }
  const years = Math.floor(days / 365)
  const months = Math.round((days % 365) / 30.44)
  if (months >= 12) {
    const totalYears = years + 1
    return `in ${totalYears} ${totalYears === 1 ? 'year' : 'years'}`
  }
  if (months > 0) {
    return `in ${years} ${years === 1 ? 'year' : 'years'} ${months} ${months === 1 ? 'month' : 'months'}`
  }
  return `in ${years} ${years === 1 ? 'year' : 'years'}`
}

function formatMonthsDistance(months) {
  if (!Number.isFinite(months) || months <= 0) return ''
  const years = Math.floor(months / 12)
  const rest = months % 12
  if (years > 0 && rest > 0) {
    return `in ${years} ${years === 1 ? 'year' : 'years'} ${rest} ${rest === 1 ? 'month' : 'months'}`
  }
  if (years > 0) return `in ${years} ${years === 1 ? 'year' : 'years'}`
  return `in ${rest} ${rest === 1 ? 'month' : 'months'}`
}

function parseReleaseDate(date, precision) {
  const match = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?$/.exec(String(date || '').trim())
  if (!match) return null
  const year = Number(match[1])
  const month = match[2] ? Number(match[2]) : null
  const day = match[3] ? Number(match[3]) : null
  if (!Number.isFinite(year) || year <= 0) return null
  const effectivePrecision =
    precision === 'day' && month && day
      ? 'day'
      : (precision === 'month' || precision === 'day') && month
        ? 'month'
        : 'year'
  return { year, month, day, precision: effectivePrecision }
}

function formatReleaseDateText(info) {
  if (!info) return 'Date TBA'
  if (info.precision === 'day' && info.month && info.day) {
    return new Date(info.year, info.month - 1, info.day).toLocaleDateString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
    })
  }
  if (info.precision === 'month' && info.month) {
    return new Date(info.year, info.month - 1, 1).toLocaleDateString(undefined, {
      year: 'numeric',
      month: 'short',
    })
  }
  return String(info.year)
}

function releasePartTitle(release, what) {
  const title = String(release?.title || '').trim()
  if (!title || title.toLowerCase() === what.toLowerCase()) return ''
  return title
}

function describeEpisodeRelease(release, nowMs) {
  const rawLabel = release?.label
  const label = String(
    rawLabel === undefined || rawLabel === null ? releaseFallbackLabel(release?.format) : rawLabel,
  ).trim()
  const episodeText =
    release?.episode != null ? `Ep ${release.episode}` : 'Next ep'
  const what = [label, episodeText].filter(Boolean).join(' · ')
  if (release?.at == null) {
    const summary = `${what} · Date TBA`
    const title = releasePartTitle(release, what)
    return {
      tone: 'tba',
      kind: 'episode',
      what,
      dateText: 'Date TBA',
      relativeText: null,
      chipLabel: 'Date TBA',
      summary,
      detail: [title, summary].filter(Boolean).join(' · '),
    }
  }
  const airingMs = Number(release.at) * 1000
  if (!Number.isFinite(airingMs)) return null
  const diff = airingMs - nowMs
  if (diff <= -2 * 3600 * 1000) return null
  const dateText = formatUnixDate(release.at)
  const title = releasePartTitle(release, what)
  if (diff <= 0) {
    const summary = `${what} · ${dateText} — airing now`
    return {
      tone: 'now',
      kind: 'episode',
      what,
      dateText,
      relativeText: 'airing now',
      chipLabel: 'Airing now',
      summary,
      detail: [title, summary].filter(Boolean).join(' · '),
    }
  }
  const relativeText = formatReleaseDistance(diff)
  const summary = `${what} · ${dateText} — ${relativeText}`
  return {
    tone: diff < RELEASE_DAY_MS ? 'soon' : 'normal',
    kind: 'episode',
    what,
    dateText,
    relativeText,
    chipLabel: relativeText,
    summary,
    detail: [title, summary].filter(Boolean).join(' · '),
  }
}

function describePremiereRelease(release, nowMs) {
  const rawLabel = release?.label
  const what = String(
    (rawLabel === undefined || rawLabel === null ? releaseFallbackLabel(release?.format) : rawLabel) ||
      'Next release',
  ).trim()
  const parsed = parseReleaseDate(release?.date, release?.date_precision)
  const title = releasePartTitle(release, what)
  if (!parsed) {
    const summary = `${what} · Date TBA`
    return {
      tone: 'tba',
      kind: 'premiere',
      what,
      dateText: 'Date TBA',
      relativeText: null,
      chipLabel: 'Date TBA',
      summary,
      detail: [title, summary].filter(Boolean).join(' · '),
    }
  }
  const dateText = formatReleaseDateText(parsed)
  const now = new Date(nowMs)
  let relativeText = null
  let tone = 'normal'
  if (parsed.precision === 'day' && parsed.month && parsed.day) {
    const target = new Date(parsed.year, parsed.month - 1, parsed.day)
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
    const dayDiff = Math.round((target.getTime() - today.getTime()) / RELEASE_DAY_MS)
    if (dayDiff === 0) {
      relativeText = 'today'
      tone = 'soon'
    } else if (dayDiff > 0) {
      relativeText = formatReleaseDistance(dayDiff * RELEASE_DAY_MS)
      tone = dayDiff <= 7 ? 'soon' : 'normal'
    }
  } else if (parsed.precision === 'month' && parsed.month) {
    const monthsDiff =
      (parsed.year - now.getFullYear()) * 12 + (parsed.month - 1 - now.getMonth())
    if (monthsDiff === 0) {
      relativeText = 'this month'
      tone = 'soon'
    } else if (monthsDiff > 0) {
      relativeText = formatMonthsDistance(monthsDiff)
      tone = monthsDiff <= 1 ? 'soon' : 'normal'
    }
  } else {
    const yearsDiff = parsed.year - now.getFullYear()
    if (yearsDiff === 0) {
      relativeText = 'this year'
      tone = 'soon'
    } else if (yearsDiff > 0) {
      relativeText = `in ${yearsDiff} ${yearsDiff === 1 ? 'year' : 'years'}`
    }
  }
  const summary = relativeText
    ? `${what} · ${dateText} — ${relativeText}`
    : `${what} · ${dateText}`
  return {
    tone,
    kind: 'premiere',
    what,
    dateText,
    relativeText,
    chipLabel: relativeText || dateText,
    summary,
    detail: [title, summary].filter(Boolean).join(' · '),
  }
}

export function nextReleaseInfo(entry, nowMs = Date.now()) {
  if (!entry) return null
  const release = entry.next_release
  if (entry.media_type === 'MANGA') {
    if (release?.kind !== 'chapter' || entry.status === 'FINISHED') return null
    const today = new Date(nowMs)
    const date = parseReleaseDate(release.date, release.date_precision)
    const past = date && new Date(date.year, date.month - 1, date.day).getTime() <
      new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime()
    return describePremiereRelease(past ? { ...release, date: null } : release, nowMs)
  }
  if (release && typeof release === 'object') {
    if (release.kind === 'premiere') return describePremiereRelease(release, nowMs)
    return describeEpisodeRelease(release, nowMs)
  }
  if (entry.next_airing_at == null) return null
  return describeEpisodeRelease(
    {
      kind: 'episode',
      label: '',
      format: 'TV',
      episode: entry.next_airing_episode,
      at: entry.next_airing_at,
      title: entry.title,
    },
    nowMs,
  )
}

export const nextAiringInfo = nextReleaseInfo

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
