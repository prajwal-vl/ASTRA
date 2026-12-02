import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Note: no manualChunks - splitting React Three Fiber away from React creates a circular
// chunk dependency that breaks React internals at runtime (verified in browser testing).
export default defineConfig({
  plugins: [react()],
  // prepare this at startup; otherwise Vite reloads the page the first time the STL viewer is opened
  optimizeDeps: { include: ["three/examples/jsm/loaders/STLLoader.js"] },
  server: { port: 5173, host: true },
  build: { chunkSizeWarningLimit: 1600 },
  test: { environment: "node" },
} as any);
