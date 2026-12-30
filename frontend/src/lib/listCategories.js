export const MEDIA_FILTERS = [
  ['ALL', 'All'],
  ['ANIME', 'Anime'],
  ['MANGA', 'Manga'],
]

export const ROMANCE_FILTERS = [...MEDIA_FILTERS, ['ROMANCE', 'Romance']]

export function splitCategory(entry) {
  return entry.category === 'ROMANCE' ? 'ROMANCE' : entry.media_type
}

export function matchesListFilter(entry, filter, romanceMode) {
  return filter === 'ALL' || (romanceMode ? splitCategory(entry) : entry.media_type) === filter
}

export function countListCategories(entries, romanceMode) {
  const counts = { ALL: entries.length, ANIME: 0, MANGA: 0, ROMANCE: 0 }
  for (const entry of entries) {
    counts[romanceMode ? splitCategory(entry) : entry.media_type] += 1
  }
  return counts
}
