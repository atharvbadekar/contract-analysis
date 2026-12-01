/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
      },
      colors: {
        aegis: {
          bg: '#080D19',
          sidebar: '#0D1424',
          card: '#111827',
          elevated: '#182235',
          violet: '#7C3AED',
          teal: '#14B8A6',
          blue: '#3B82F6',
          success: '#10B981',
          warning: '#F59E0B',
          danger: '#EF4444',
          border: '#253249',
        },
      },
    },
  },
  plugins: [],
};
