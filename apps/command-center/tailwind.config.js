/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}', '../research-dashboard/src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ultron: {
          canvas: '#0B0F17',
          surface: '#111827',
          surfaceAlt: '#161E2E',
          border: '#1F2937',
          accent: '#3B82F6',
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
    },
  },
  plugins: [],
};
