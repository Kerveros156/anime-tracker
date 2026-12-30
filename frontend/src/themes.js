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
    tagline: 'The original dark look, redrawn — midnight indigo, violet glow and cinematic type.',
    themeColor: '#080912',
    preview: {
      bg: '#080912',
      border: 'rgba(191,181,255,0.16)',
      pattern:
        'radial-gradient(circle at 1px 1px, rgba(226,232,255,0.08) 1px, transparent 0), radial-gradient(120px 84px at 86% 0%, rgba(134,118,250,0.5), transparent 72%)',
      patternSize: '10px 10px, auto',
      side: '#0a0b15',
      sideBorder: 'rgba(160,155,255,0.16)',
      onSide: '#f0f1fc',
      card: '#121424',
      cardBorder: 'rgba(255,255,255,0.1)',
      cardShadow: '0 10px 22px -12px rgba(0,0,0,0.95)',
      text: '#eef1fc',
      accent: '#8676fa',
      accentText: '#ffffff',
      chip: '#1c1f36',
      font: "'Bricolage Grotesque', 'DM Sans', sans-serif",
      radius: '5px',
    },
  },
  {
    id: 'phosphor',
    name: 'Phosphor',
    tagline: 'Retro CRT terminal — soft phosphor green, scanlines and monospace type.',
    themeColor: '#060c08',
    preview: {
      bg: '#060c08',
      border: 'rgba(74,214,134,0.3)',
      pattern: 'repeating-linear-gradient(0deg, rgba(0,0,0,0.22) 0 1px, transparent 1px 4px)',
      patternSize: 'auto',
      side: '#050b07',
      sideBorder: 'rgba(74,214,134,0.16)',
      onSide: '#b2d8c2',
      card: '#0a140d',
      cardBorder: 'rgba(74,214,134,0.2)',
      cardShadow: '0 0 12px -4px rgba(74,214,134,0.25)',
      text: '#b2d8c0',
      accent: '#4ad686',
      accentText: '#04120a',
      chip: '#12251a',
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
