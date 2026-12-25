/** Revisar: cambiar de archivo no tira sin preguntar lo elegido a mano. */

import { abrir, boton, cargar, csv, expect, seguir, test } from "../comun";

test("revisar: cambiar de archivo con algo elegido pregunta antes", async ({ page }) => {
  await abrir(page, "Revisar un archivo");
  await cargar(page, csv("altas.csv", "NOMBRE,CORREO", "Ana,ana@example.com"));
  await seguir(page, "Continuar", "Qué revisar");
  await page.getByLabel("Revisión de CORREO").selectOption("Fecha");
  await boton(page, "Atrás").click();
  await boton(page, "Cambiar «altas.csv»").click();
  const dialogo = page.getByRole("dialog");
  await expect(dialogo.getByText("¿Cambiar el archivo?")).toBeVisible();
  await dialogo.getByRole("button", { name: "Cancelar" }).click();
  await seguir(page, "Continuar", "Qué revisar");
  await expect(page.getByLabel("Revisión de CORREO")).toHaveValue("fecha");
});
