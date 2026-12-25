import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:5070" } },
  // Fonts stay as files, because the app's security header allows them only from itself.
  build: { assetsInlineLimit: 0 },
  test: { environment: "jsdom", globals: true },
});
