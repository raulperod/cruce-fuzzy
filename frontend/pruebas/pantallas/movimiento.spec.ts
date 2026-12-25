/** El movimiento no estorba: lo que ya entró no vuelve a entrar y lo cerrado no se queda. */

import { abrir, boton, cargar, ejemplo, enPaso, expect, seguir, test } from "../comun";

test("después de «Atrás», cambiar algo no hace entrar el paso otra vez", async ({ page }) => {
  await abrir(page, "Cruzar dos archivos");
  await cargar(page, ejemplo("padron_ejemplo.csv"));
  await cargar(page, ejemplo("expedientes_ejemplo.xlsx"));
  await seguir(page, "Continuar", "Columnas a comparar");
  await seguir(page, "Continuar", "Similitud");
  await boton(page, "Atrás").click();
  await enPaso(page, "Columnas a comparar");
  await expect(page.locator(".paso")).toHaveAttribute("data-direccion", "atras");
  await boton(page, "Comparar otro dato").click();
  await expect(boton(page, "Quitar el dato 2")).toBeVisible();
  await expect(page.locator(".paso")).toHaveAttribute("data-direccion", "atras");
});

test("un diálogo cerrado se vacía, y se puede volver a abrir a medio cerrar", async ({ page }) => {
  await abrir(page, "Cruzar dos archivos");
  await cargar(page, ejemplo("padron_ejemplo.csv"));
  const terminar = page.getByRole("banner").getByRole("button", { name: /^Terminar/ });
  await terminar.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  // Lo que se está yendo ya no se puede usar.
  await expect(page.locator("dialog").first()).toHaveJSProperty("inert", true);
  await terminar.click();
  await expect(page.getByRole("dialog").getByRole("button", { name: "Cancelar" })).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(page.locator("dialog").getByText("Cancelar")).toHaveCount(0);
});
