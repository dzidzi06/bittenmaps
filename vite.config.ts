import { defineConfig } from "vite";
import { resolve } from "node:path";
export default defineConfig({build:{outDir:"public/solar-app",emptyOutDir:true,cssCodeSplit:false,rollupOptions:{input:resolve(process.cwd(),"solar/index.tsx"),output:{entryFileNames:"solar.js",chunkFileNames:"chunks/[name]-[hash].js",assetFileNames:(asset)=>asset.name?.endsWith(".css")?"assets/solar.css":"assets/[name]-[hash][extname]"}}}});
