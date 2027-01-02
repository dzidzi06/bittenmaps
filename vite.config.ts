import { defineConfig } from "vite";
import { resolve } from "node:path";
export default defineConfig({build:{outDir:"public/solar-app",emptyOutDir:true,rollupOptions:{input:resolve(process.cwd(),"solar/index.tsx"),output:{entryFileNames:"solar.js",chunkFileNames:"chunks/[name]-[hash].js",assetFileNames:"assets/[name]-[hash][extname]"}}}});
