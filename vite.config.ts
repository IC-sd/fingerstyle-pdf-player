import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import { alphaTab } from '@coderline/alphatab-vite';
// @ts-expect-error Local build plugin intentionally remains executable JS.
import { alphaTabWorkletLifecycle } from './scripts/alphatab-worklet-patch.mjs';

export default defineConfig({
  base: './',
  plugins: [vue(), alphaTabWorkletLifecycle(), alphaTab({ assetOutputDir: false })],
  worker: { plugins: () => [alphaTabWorkletLifecycle()] },
  server: { host: '127.0.0.1', port: 5173, strictPort: true },
});
