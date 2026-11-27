import { defineConfig } from 'vite';

// Static SPA. `npm run build` outputs ./dist, deployable to Vercel, Netlify,
// GitHub Pages or Cloudflare Pages. `base` is './' so it works from any sub-path.
export default defineConfig({
  base: './',
  build: { outDir: 'dist', sourcemap: true },
});
