/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        spotify: '#1DB954',
        tidal: '#00FFFF',
      },
    },
  },
  plugins: [],
}
