import tailwindcss from '@tailwindcss/vite';
import vue from '@vitejs/plugin-vue';
import { defineConfig } from 'vite';
import { alasBridgePlugin } from './server/alasBridgePlugin';

export default defineConfig({
  plugins: [vue(), tailwindcss(), alasBridgePlugin()],
  build: {
    target: 'es2022',
    rollupOptions: {
      output: {
        manualChunks: {
          vendor: ['vue', '@tanstack/vue-virtual'],
        },
      },
    },
  },
});
