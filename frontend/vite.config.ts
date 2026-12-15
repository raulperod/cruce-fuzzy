import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// En desarrollo el frontend corre en el 5173 y habla con el backend del 8000
// a través de este proxy. En producción se construye a dist/ y lo sirve el
// propio backend, así que no hay CORS ni configuración que ajustar.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: false,
      },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    rollupOptions: {
      output: {
        // Los iconos, en un solo archivo: con cada asistente aparte, Vite sacaba seis
        // trozos diminutos de iconos compartidos.
        manualChunks(id) {
          if (id.includes("node_modules/lucide-react")) return "iconos";
          return undefined;
        },
      },
    },
  },
});
