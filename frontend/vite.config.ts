import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig, type Plugin } from 'vite'

/**
 * The app is loaded from a file:// URL (no local web server, so no open port).
 * Browsers refuse ES-module scripts and `crossorigin` requests on file://, so the build
 * emits one classic script and this plugin rewrites the tags in index.html to match.
 */
function classicScriptsForFileUrl(): Plugin {
  return {
    name: 'classic-scripts-for-file-url',
    enforce: 'post',
    transformIndexHtml(html) {
      return html
        .replace(/<script type="module" crossorigin src="([^"]+)"><\/script>/g, '<script defer src="$1"></script>')
        .replace(/<link rel="stylesheet" crossorigin href="([^"]+)">/g, '<link rel="stylesheet" href="$1">')
    },
  }
}

export default defineConfig({
  base: './',
  plugins: [svelte(), classicScriptsForFileUrl()],
  build: {
    target: 'es2022',
    cssCodeSplit: false,
    modulePreload: false,
    assetsInlineLimit: 0,
    rollupOptions: { output: { format: 'iife', inlineDynamicImports: true } },
  },
})
