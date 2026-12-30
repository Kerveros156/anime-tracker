const token = (name) => `rgb(var(--${name}) / <alpha-value>)`

const statusShades = {
  amber: [100, 500, 600, 700, 800, 900, 950],
  emerald: [50, 100, 300, 500, 600, 700, 800, 900, 'fg'],
  indigo: [500, 600, 700, 800],
  orange: [500, 700, 800],
  rose: [50, 100, 200, 500, 600, 700, 800, 900, 950],
  sky: [300, 500, 600, 700, 800],
}

const statusColors = Object.fromEntries(
  Object.entries(statusShades).map(([family, shades]) => [
    family,
    Object.fromEntries(shades.map((shade) => [shade, token(`${family}-${shade}`)])),
  ]),
)

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        paper: {
          DEFAULT: token('paper'),
          50: token('paper-50'),
          100: token('paper-100'),
          200: token('paper-200'),
          300: token('paper-300'),
          400: token('paper-400'),
          500: token('paper-500'),
        },
        ink: {
          DEFAULT: token('ink'),
          950: token('ink-950'),
          900: token('ink-900'),
          850: token('ink-850'),
          800: token('ink-800'),
          700: token('ink-700'),
          600: token('ink-600'),
          500: token('ink-500'),
          400: token('ink-400'),
          300: token('ink-300'),
        },
        brand: {
          50: token('brand-50'),
          100: token('brand-100'),
          200: token('brand-200'),
          300: token('brand-300'),
          400: token('brand-400'),
          500: token('brand-500'),
          600: token('brand-600'),
          700: token('brand-700'),
          800: token('brand-800'),
          900: token('brand-900'),
          fg: token('brand-fg'),
        },
        night: {
          DEFAULT: token('night'),
          50: token('night-50'),
          100: token('night-100'),
          200: token('night-200'),
          300: token('night-300'),
          400: token('night-400'),
          500: token('night-500'),
        },
        ...statusColors,
      },
      fontFamily: {
        sans: ['var(--font-sans)'],
        display: ['var(--font-display)'],
        mono: ['var(--font-mono)'],
      },
      borderRadius: {
        sm: 'var(--radius-sm)',
        DEFAULT: 'var(--radius)',
        md: 'var(--radius-md)',
        lg: 'var(--radius-lg)',
        xl: 'var(--radius-xl)',
        '2xl': 'var(--radius-2xl)',
        '3xl': 'var(--radius-3xl)',
      },
      boxShadow: {
        xs: 'var(--shadow-xs)',
        card: 'var(--shadow-card)',
        lift: 'var(--shadow-lift)',
        float: 'var(--shadow-float)',
        tiny: 'var(--shadow-tiny)',
        chip: 'var(--shadow-chip)',
        frame: 'var(--shadow-frame)',
        soft: 'var(--shadow-soft)',
        ink: 'var(--shadow-ink)',
        'ink-lg': 'var(--shadow-ink-lg)',
        seal: 'var(--shadow-seal)',
        brand: 'var(--shadow-brand)',
        'brand-lg': 'var(--shadow-brand-lg)',
        'brand-rank': 'var(--shadow-brand-rank)',
        'brand-pop': 'var(--shadow-brand-pop)',
        nav: 'var(--shadow-nav)',
        'emerald-ring': 'var(--shadow-emerald-ring)',
      },
      keyframes: {
        'fade-in': {
          from: { opacity: '0', transform: 'translateY(6px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
        'fade-up': {
          from: { opacity: '0', transform: 'translateY(14px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
        'scale-in': {
          from: { opacity: '0', transform: 'scale(0.97) translateY(6px)' },
          to: { opacity: '1', transform: 'scale(1) translateY(0)' },
        },
        'slide-in-right': {
          from: { opacity: '0', transform: 'translateX(18px)' },
          to: { opacity: '1', transform: 'translateX(0)' },
        },
        'pulse-soft': {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.45' },
        },
        shimmer: {
          '0%': { backgroundPosition: '-200% 0' },
          '100%': { backgroundPosition: '200% 0' },
        },
        blink: {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0' },
        },
        floaty: {
          '0%, 100%': { transform: 'translateY(0)' },
          '50%': { transform: 'translateY(-6px)' },
        },
        'stamp-in': {
          from: { opacity: '0', transform: 'scale(1.25) rotate(-6deg)' },
          to: { opacity: '1', transform: 'scale(1) rotate(0deg)' },
        },
      },
      animation: {
        'fade-in': 'fade-in 0.28s ease-out both',
        'fade-up': 'fade-up 0.4s cubic-bezier(0.22, 1, 0.36, 1) both',
        'scale-in': 'scale-in 0.2s cubic-bezier(0.22, 1, 0.36, 1) both',
        'slide-in-right': 'slide-in-right 0.3s cubic-bezier(0.22, 1, 0.36, 1) both',
        'pulse-soft': 'pulse-soft 1.6s ease-in-out infinite',
        shimmer: 'shimmer 1.8s linear infinite',
        blink: 'blink 1s step-end infinite',
        floaty: 'floaty 5s ease-in-out infinite',
        'stamp-in': 'stamp-in 0.32s cubic-bezier(0.22, 1, 0.36, 1) both',
      },
    },
  },
  plugins: [],
}
