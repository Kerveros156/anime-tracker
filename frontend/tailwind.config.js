/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        paper: {
          DEFAULT: '#f4efe3',
          50: '#fcf9f1',
          100: '#f4efe3',
          200: '#ebe1cd',
          300: '#dfd2b8',
          400: '#cdbb98',
          500: '#b39f79',
        },
        ink: {
          DEFAULT: '#17130d',
          950: '#110e09',
          900: '#17130d',
          850: '#1c1710',
          800: '#241e15',
          700: '#362e21',
          600: '#544a39',
          500: '#746856',
          400: '#978a75',
          300: '#bcb09c',
        },
        brand: {
          50: '#fef5f1',
          100: '#fce6dc',
          200: '#f8cab9',
          300: '#f0a28c',
          400: '#e47157',
          500: '#cf452b',
          600: '#b3341e',
          700: '#932917',
          800: '#762314',
          900: '#601f14',
        },
        night: '#15110b',
      },
      fontFamily: {
        sans: [
          '"DM Sans"',
          'Segoe UI Variable Text',
          'Segoe UI',
          'system-ui',
          '-apple-system',
          'sans-serif',
        ],
        display: [
          '"Bricolage Grotesque"',
          '"DM Sans"',
          'Segoe UI Variable Display',
          'Segoe UI',
          'system-ui',
          'sans-serif',
        ],
        mono: ['"JetBrains Mono"', 'Cascadia Code', 'Consolas', 'ui-monospace', 'monospace'],
      },
      boxShadow: {
        card: '3px 3px 0 0 rgba(23, 19, 13, 0.10)',
        lift: '6px 6px 0 0 rgba(23, 19, 13, 0.16)',
        float: '10px 10px 0 0 rgba(23, 19, 13, 0.22)',
        ink: '2px 2px 0 0 #17130d',
        'ink-lg': '4px 4px 0 0 #17130d',
        seal: '2px 2px 0 0 rgba(23, 19, 13, 0.85)',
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
