import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig({
  base: '/captae/', publicDir: false,
  plugins: [react(), tailwind()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: { proxy: { '/v1/promotions': 'http://127.0.0.1:8791', '/captae/api': 'http://127.0.0.1:8791', '/captae/admin/api': 'http://127.0.0.1:8791' } },
  build: {
    outDir: 'dist', assetsDir: '', cssCodeSplit: false,
    rolldownOptions: { output: { entryFileNames: 'app.js', codeSplitting: false,
      assetFileNames: asset => asset.names?.some(n => n.endsWith('.css')) ? 'style.css' : '[name][extname]' } }
  }
})
