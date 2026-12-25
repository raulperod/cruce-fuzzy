/** Entrar con usuario y contraseña, y lo que ve cada papel. */

import type { Page } from "@playwright/test";

import { boton, cabe, expect, test } from "../comun";

async function entrar(page: Page, usuario: string, contrasena: string): Promise<void> {
  await page.getByLabel("Usuario").fill(usuario);
  await page.getByLabel("Contraseña", { exact: true }).fill(contrasena);
  await boton(page, "Entrar").click();
}
const CONTRASENA = process.env.PRUEBAS_CONTRASENA!;
const menu = (page: Page) => page.locator('button[aria-haspopup="menu"]');

test("con otra contraseña no se entra", async ({ page }) => {
  await page.goto("/");
  await entrar(page, "nadie", `${CONTRASENA}-otra`);
  await expect(page.getByRole("alert")).toContainText("No se pudo entrar");
  await expect(page.getByLabel("Contraseña", { exact: true })).toHaveValue("");
  await expect(page.getByLabel("Contraseña", { exact: true })).toBeFocused();
  await expect(page.getByLabel("Contraseña", { exact: true })).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByRole("heading", { name: "¿Qué quiere hacer?" })).toHaveCount(0);
});

test("una administradora ve Usuarios y Actividad", async ({ page }) => {
  await page.goto("/");
  await entrar(page, "jefa", CONTRASENA);
  await expect(page.getByRole("heading", { name: "¿Qué quiere hacer?" })).toBeVisible();
  await menu(page).click();
  await page.getByRole("menuitem", { name: "Usuarios" }).click();
  await expect(page.locator("main")).toContainText("capturista");
  await menu(page).click();
  await page.getByRole("menuitem", { name: "Actividad" }).click();
  await expect(page.locator("main")).toContainText("jefa");
});

test("quien no administra no las ve, y al salir hay que volver a entrar", async ({ page }) => {
  await page.goto("/");
  await entrar(page, "capturista", CONTRASENA);
  await expect(page.getByRole("heading", { name: "¿Qué quiere hacer?" })).toBeVisible();
  await menu(page).click();
  await expect(page.getByRole("menuitem", { name: "Salir" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "Usuarios" })).toHaveCount(0);
  await expect(page.getByRole("menuitem", { name: "Actividad" })).toHaveCount(0);
  await expect(page.getByRole("menuitem", { name: /Estado/ })).toHaveCount(0);
  // Tampoco pidiéndolo al servidor sin pasar por el menú.
  expect((await page.request.get("/api/usuarios")).status()).toBe(403);
  expect((await page.request.get("/api/estado")).status()).toBe(403);
  await page.getByRole("menuitem", { name: "Salir" }).click();
  const confirmar = page.getByRole("dialog").getByRole("button", { name: /Salir/ });
  await expect(confirmar.or(boton(page, "Entrar"))).toBeVisible();
  if (await confirmar.isVisible()) await confirmar.click();
  await expect(boton(page, "Entrar")).toBeVisible();
  await page.reload();
  await expect(boton(page, "Entrar")).toBeVisible();
});

test("el estado del servidor, con su aviso en el menú", async ({ page }) => {
  await page.goto("/");
  await entrar(page, "jefa", CONTRASENA);
  // El servidor de las pruebas no tiene ninguna copia de su base.
  await expect(menu(page)).toHaveAccessibleName(/aviso/);
  await menu(page).click();
  await page.getByRole("menuitem", { name: /^Estado del servidor/ }).click();
  await expect(page.getByRole("heading", { name: "Estado del servidor" })).toBeFocused();
  await expect(page.getByText("No hay ninguna copia diaria de la base de usuarios")).toBeVisible();
  await expect(page.getByText(/GB de .* GB/).first()).toBeVisible();
  await expect(page.getByText("No hay ningún trabajo en marcha ni esperando.")).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  await cabe(page);
});

const RESPUESTA = {
  avisos: [],
  equipo: { disco: null, memoria: null, temperatura: 48.3, segundos_encendido: 93_600, version: "2026-12-24 8eba7d1" },
  copias: { ultima: new Date().toISOString(), cuantas: 7, ocupan: 2_048 },
  trabajos: [
    { trabajo: "cruzar", nombre: "Ana López", en_cola: false, segundos: 185, porcentaje: 40.9 },
    { trabajo: "unir", nombre: "", en_cola: true, segundos: 20, porcentaje: 0 },
  ],
  sesiones: 2,
  fallas: [{ trabajo: "unir", motivo: "ARCHIVO_CORRUPTO", cuantas: 2, ultima: new Date().toISOString() }],
  desde: "2026-12-18",
};

test("el estado se actualiza solo, y se detiene si nadie lo usa", async ({ page }) => {
  let veces = 0;
  await page.route("**/api/estado", (ruta) => {
    veces += 1;
    return ruta.fulfill({ json: RESPUESTA });
  });
  await page.clock.install();
  await page.goto("/");
  await entrar(page, "jefa", CONTRASENA);
  await menu(page).click();
  await page.getByRole("menuitem", { name: "Estado del servidor", exact: true }).click();
  await expect(page.getByText("Todo en orden")).toBeVisible();
  await expect(page.getByText("1 día 2 h")).toBeVisible();
  await expect(page.getByText("Ana López · Cruzar")).toBeVisible();
  await expect(page.getByText("3 min · 40 %")).toBeVisible();
  await expect(page.getByText("Cuenta borrada · Unir")).toBeVisible();
  await expect(page.getByText("No disponible en este equipo")).toHaveCount(2);

  const antes = veces;
  await page.clock.runFor(10_000);
  await expect.poll(() => veces).toBe(antes + 1);
  await page.clock.runFor(10 * 60_000);
  await expect(page.getByText(/Dejó de actualizarse sola/)).toBeVisible();
  const parada = veces;
  await page.clock.runFor(5 * 60_000);
  expect(veces).toBe(parada);
  await boton(page, "Actualizar").click();
  // Enseguida: no por la actualización automática, que llegaría a los 10 s.
  await expect.poll(() => veces, { timeout: 4_000 }).toBeGreaterThan(parada);
  await expect(page.getByText(/Dejó de actualizarse sola/)).toHaveCount(0);

  await boton(page, "Ver en Actividad").click();
  await expect(page.getByLabel("Desde")).toHaveValue("2026-12-18");
});
