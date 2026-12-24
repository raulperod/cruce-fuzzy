/** Entrar con usuario y contraseña, y lo que ve cada papel. */

import type { Page } from "@playwright/test";

import { boton, expect, test } from "../comun";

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
  // Tampoco pidiéndolo al servidor sin pasar por el menú.
  expect((await page.request.get("/api/usuarios")).status()).toBe(403);
  await page.getByRole("menuitem", { name: "Salir" }).click();
  const confirmar = page.getByRole("dialog").getByRole("button", { name: /Salir/ });
  await expect(confirmar.or(boton(page, "Entrar"))).toBeVisible();
  if (await confirmar.isVisible()) await confirmar.click();
  await expect(boton(page, "Entrar")).toBeVisible();
  await page.reload();
  await expect(boton(page, "Entrar")).toBeVisible();
});
