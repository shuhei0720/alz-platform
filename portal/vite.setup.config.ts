import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 初期設定アプリ（src/alzsetup）の画面。ポータルの部品を使う。
export default defineConfig({
  plugins: [react()],
  // 紹介ページの画像は、初期設定では使わない。
  publicDir: false,
  build: {
    outDir: "../src/alzsetup/static",
    emptyOutDir: true,
    rollupOptions: { input: "setup.html" },
  },
});
