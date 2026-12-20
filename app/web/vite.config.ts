import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Built to plain files that the API serves itself. Fonts stay separate files, so nothing comes from the internet.
export default defineConfig({
  plugins: [react()],
  build: { assetsInlineLimit: 0, chunkSizeWarningLimit: 900 },
});
