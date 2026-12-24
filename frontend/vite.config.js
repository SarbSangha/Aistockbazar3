import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Option 3 runs beside options 1 and 2: its own ports so all three can be open at once.
const API = process.env.VITE_API_PROXY || 'http://127.0.0.1:8020';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5176,
    proxy: {
      '/api': API,
      '/media': API,
    },
  },
});
