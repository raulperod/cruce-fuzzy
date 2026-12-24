import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import { join } from "node:path";

import { defineConfig } from "@playwright/test";

const AQUI = import.meta.dirname;
const VENV = join(AQUI, "..", "backend", ".venv");
const PYTHON = [join(VENV, "Scripts", "python.exe"), join(VENV, "bin", "python")].find(existsSync);
if (!PYTHON) throw new Error("No se encontró backend/.venv: ejecute antes scripts/iniciar.");

// Lo que dejan las pruebas va dentro de node_modules: ni en git ni en el .zip.
const CARPETA = join(AQUI, "node_modules", ".pruebas");
const PUERTO = 8123;
const PUERTO_CON_USUARIOS = 8124;

// Al azar en cada vez, y no escrita aquí. Los procesos de Playwright la heredan.
process.env.PRUEBAS_CONTRASENA ??= `Prueba-${randomBytes(9).toString("hex")}`;

const servidor = (puerto: number, ...opciones: string[]) => ({
  command: [
    `"${PYTHON}"`,
    `"${join(AQUI, "pruebas", "servidor.py")}"`,
    puerto,
    `"${join(CARPETA, `servidor-${puerto}`)}"`,
    ...opciones,
  ].join(" "),
  url: `http://127.0.0.1:${puerto}/`,
  reuseExistingServer: false,
});

export default defineConfig({
  testDir: "pruebas",
  outputDir: join(CARPETA, "fallas"),
  fullyParallel: true,
  workers: 3,
  // Ni un reintento: una prueba que falla a veces hay que arreglarla.
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  reporter: "list",
  timeout: 45_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: `http://127.0.0.1:${PUERTO}`,
    actionTimeout: 10_000,
    locale: "es-MX",
    viewport: { width: 1280, height: 900 },
    // En este equipo, el Edge que ya hay; en GitHub, el Chromium que se descarga.
    channel: process.platform === "win32" ? "msedge" : undefined,
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "logica", testDir: "pruebas/logica" },
    { name: "pantallas", testDir: "pruebas/pantallas" },
    {
      name: "celular",
      testMatch: "pantallas/tareas.spec.ts",
      use: { viewport: { width: 375, height: 812 } },
    },
    {
      name: "usuarios",
      testDir: "pruebas/usuarios",
      use: { baseURL: `http://127.0.0.1:${PUERTO_CON_USUARIOS}` },
    },
  ],
  webServer: [servidor(PUERTO), servidor(PUERTO_CON_USUARIOS, "--con-usuarios")],
});
