export const DEFAULT_THEME = 'editorial'

export const THEMES = [
  {
    id: 'editorial',
    name: 'Editorial',
    tagline: 'Ink on warm paper, vermilion accents and magazine type.',
    themeColor: '#f4efe3',
    preview: {
      bg: '#f4efe3',
      border: 'rgba(23,19,13,0.22)',
      pattern: 'radial-gradient(circle at 1px 1px, rgba(23,19,13,0.13) 1px, transparent 0)',
      patternSize: '8px 8px',
      side: '#15110b',
      sideBorder: 'rgba(252,249,241,0.08)',
      onSide: '#fcf9f1',
      card: '#fcf9f1',
      cardBorder: 'rgba(23,19,13,0.18)',
      cardShadow: '2px 2px 0 0 rgba(23,19,13,0.16)',
      text: '#17130d',
      accent: '#cf452b',
      accentText: '#fcf9f1',
      chip: '#ebe1cd',
      font: "'Bricolage Grotesque', 'DM Sans', sans-serif",
      radius: '4px',
    },
  },
  {
    id: 'classic',
    name: 'Midnight',
    tagline: 'The original dark look — violet glow, glass panels and soft shadows.',
    themeColor: '#08090d',
    preview: {
      bg: '#08090d',
      border: 'rgba(255,255,255,0.12)',
      pattern: 'radial-gradient(120px 90px at 82% 0%, rgba(117,99,234,0.4), transparent 72%)',
      patternSize: 'auto',
      side: '#0b0d13',
      sideBorder: 'rgba(255,255,255,0.07)',
      onSide: '#e2e8f0',
      card: '#101219',
      cardBorder: 'rgba(255,255,255,0.09)',
      cardShadow: '0 10px 22px -12px rgba(0,0,0,0.95)',
      text: '#e2e8f0',
      accent: '#8b7cf6',
      accentText: '#ffffff',
      chip: '#181c26',
      font: "'Segoe UI Variable Display', 'Segoe UI', sans-serif",
      radius: '6px',
    },
  },
  {
    id: 'phosphor',
    name: 'Phosphor',
    tagline: 'Retro CRT terminal — green glow, scanlines and monospace type.',
    themeColor: '#030a06',
    preview: {
      bg: '#030a06',
      border: 'rgba(57,255,136,0.32)',
      pattern: 'repeating-linear-gradient(0deg, rgba(0,0,0,0.35) 0 1px, transparent 1px 3px)',
      patternSize: 'auto',
      side: '#010603',
      sideBorder: 'rgba(57,255,136,0.18)',
      onSide: '#b4ffd0',
      card: '#06120b',
      cardBorder: 'rgba(57,255,136,0.24)',
      cardShadow: '0 0 14px -4px rgba(57,255,136,0.45)',
      text: '#b4ffd0',
      accent: '#39ff88',
      accentText: '#02140a',
      chip: '#091c11',
      font: "'JetBrains Mono', Consolas, monospace",
      radius: '2px',
    },
  },
]

export function normalizeTheme(value) {
  const id = String(value || '').trim().toLowerCase()
  return THEMES.some((theme) => theme.id === id) ? id : DEFAULT_THEME
}

export function themeById(value) {
  const id = normalizeTheme(value)
  return THEMES.find((theme) => theme.id === id) || THEMES[0]
}
