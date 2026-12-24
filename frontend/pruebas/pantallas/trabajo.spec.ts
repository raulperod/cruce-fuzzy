/** Que no se pierda ni se confunda el trabajo, y los errores que ve la persona. */

import {
  abrir,
  boton,
  cargar,
  csv,
  descargar,
  enPaso,
  expect,
  guardarConfiguracion,
  seguir,
  test,
  usarConfiguracion,
} from "../comun";
import type { Page } from "@playwright/test";

const PERSONAS = csv(
  "personas.csv",
  "NOMBRE,CLAVE",
  "Guadalupe Rodríguez Soto,1",
  "GPE. RDZ. SOTO,2",
  "Zona Uno Norte,3",
  "XZ1 Norte,4",
  "Ana Paz,5",
);

async function hastaDuplicados(page: Page): Promise<void> {
  await abrir(page, "Encontrar duplicados");
  await cargar(page, PERSONAS);
  await seguir(page, "Continuar", "Columnas");
  await page.getByLabel("Columna a comparar").selectOption("NOMBRE");
  await seguir(page, "Continuar", "Similitud");
}

const pasoDelIndicador = (page: Page, nombre: RegExp) =>
  page.getByRole("navigation", { name: "Progreso del asistente" }).getByRole("button", { name: nombre });

test.describe("no perder el trabajo", () => {
  test("recargar la página conserva el resultado", async ({ page }) => {
    await hastaDuplicados(page);
    await seguir(page, "Buscar duplicados", "Resultado");
    await expect(page.getByText("Se encontraron 1 grupo")).toBeVisible();
    await page.reload();
    await enPaso(page, "Resultado");
    await expect(page.getByText("Se encontraron 1 grupo")).toBeVisible();
    const { contenido } = await descargar(page, "Descargar .xlsx");
    expect(Object.values(contenido.hojas)[0]).toHaveLength(3);
  });

  test("cambiar un ajuste descarta el resultado, y una fila en blanco no", async ({ page }) => {
    await hastaDuplicados(page);
    await seguir(page, "Buscar duplicados", "Resultado");
    await pasoDelIndicador(page, /Similitud/).click();
    await enPaso(page, "Similitud");
    await expect(boton(page, "Ver el resultado")).toBeVisible();
    await boton(page, /^Opciones avanzadas/).click();
    await boton(page, "Añadir una abreviatura").click();
    await expect(boton(page, "Ver el resultado")).toBeVisible();
    await page.getByLabel("Abreviatura 1", { exact: true }).fill("XZ1");
    await expect(boton(page, "Ver el resultado")).toHaveCount(0);
    await page.getByLabel("Significado de la abreviatura 1").fill("Zona Uno");
    await seguir(page, "Buscar duplicados", "Resultado");
    await expect(page.getByText("Se encontraron 2 grupos")).toBeVisible();
  });

  test("una configuración guardada deja la tarea igual", async ({ page }) => {
    await hastaDuplicados(page);
    await page.getByLabel("Umbral exacto").fill("97");
    await seguir(page, "Buscar duplicados", "Resultado");
    const { nombre, ruta } = await guardarConfiguracion(page);
    expect(nombre).toMatch(/\.crucefuzzy\.json$/);

    page.on("dialog", (dialogo) => void dialogo.accept());
    await page.evaluate(() => sessionStorage.clear());
    await abrir(page, "Encontrar duplicados");
    await usarConfiguracion(page, ruta);
    await expect(page.getByText(/^Usando «/)).toBeVisible();
    await cargar(page, PERSONAS);
    await seguir(page, "Continuar", "Columnas");
    await expect(page.getByLabel("Columna a comparar")).toHaveValue("NOMBRE");
    await seguir(page, "Continuar", "Similitud");
    await expect(page.getByLabel("Umbral exacto")).toHaveValue("97");
  });

  test("ir a otra tarea y volver encuentra lo que había", async ({ page }) => {
    await hastaDuplicados(page);
    await boton(page, "Otra tarea").click();
    await boton(page, "Continuar: Encontrar duplicados").click();
    await enPaso(page, "Similitud");
  });

  test("terminar sin descargar avisa, y se puede cancelar", async ({ page }) => {
    await hastaDuplicados(page);
    await seguir(page, "Buscar duplicados", "Resultado");
    await boton(page, "Terminar y borrar").click();
    const dialogo = page.getByRole("dialog");
    await expect(dialogo).toContainText("Todavía no ha descargado el resultado");
    await dialogo.getByRole("button", { name: "Cancelar" }).click();
    await enPaso(page, "Resultado");
  });
});

test.describe("errores que ve la persona", () => {
  test("un archivo dañado se dice y deja cargar otro", async ({ page }) => {
    await abrir(page, "Encontrar duplicados");
    await page.locator('main input[type="file"]').first().setInputFiles({
      name: "roto.xlsx",
      mimeType: "application/octet-stream",
      buffer: Buffer.from("esto no es un libro de Excel"),
    });
    const aviso = page.getByRole("alert");
    await expect(aviso).toBeVisible();
    await expect(aviso).not.toContainText(/Traceback|Exception|[A-Z]:\\|\/home\//);
    await cargar(page, PERSONAS);
    await expect(aviso).toHaveCount(0);
    await seguir(page, "Continuar", "Columnas");
  });

  test("una abreviatura a medias se dice, y completa funciona", async ({ page }) => {
    await hastaDuplicados(page);
    await boton(page, /^Opciones avanzadas/).click();
    await boton(page, "Añadir una abreviatura").click();
    await page.getByLabel("Abreviatura 1", { exact: true }).fill("XZ1");
    await boton(page, "Buscar duplicados").click();
    await expect(page.getByRole("alert")).toContainText(
      "Falta el significado de la abreviatura «XZ1»",
    );
    await page.getByLabel("Significado de la abreviatura 1").fill("Zona Uno");
    await seguir(page, "Buscar duplicados", "Resultado");
  });
});
