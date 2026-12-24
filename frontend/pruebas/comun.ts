/** Lo que comparten las pruebas de las pantallas: abrir una tarea, cargar archivos,
 *  pasar de paso y leer lo que se descarga. Los botones se buscan por su nombre visible:
 *  si cambia un texto común, se corrige aquí. */

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test as base, type Page } from "@playwright/test";

const RAIZ = join(import.meta.dirname, "..", "..");
const VENV = join(RAIZ, "backend", ".venv");
const PYTHON = [join(VENV, "Scripts", "python.exe"), join(VENV, "bin", "python")].find(existsSync)!;

/** La página, y al terminar falla si hubo un error interno aunque en pantalla no se note. */
export const test = base.extend({
  page: async ({ page }, usar) => {
    const errores: string[] = [];
    page.on("pageerror", (error) => errores.push(String(error)));
    page.on("console", (mensaje) => {
      // El navegador apunta así toda respuesta 4xx, también las esperadas; las 5xx, abajo.
      if (mensaje.type() === "error" && !mensaje.text().startsWith("Failed to load resource")) {
        errores.push(mensaje.text());
      }
    });
    page.on("response", (respuesta) => {
      if (respuesta.status() >= 500) errores.push(`${respuesta.status()} ${respuesta.url()}`);
    });
    await usar(page);
    expect(errores, "errores internos de la página").toEqual([]);
  },
});
export { expect };

/** Un archivo de `ejemplos/`, que son ficticios. */
export const ejemplo = (nombre: string) => join(RAIZ, "ejemplos", nombre);

/** Un .csv hecho en la prueba. */
export const csv = (name: string, ...lineas: string[]) => ({
  name,
  mimeType: "text/csv",
  buffer: Buffer.from(lineas.join("\n"), "utf-8"),
});

type Archivo = string | ReturnType<typeof csv>;

export async function abrir(page: Page, tarea: string): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: `Empezar: ${tarea}` }).click();
  await expect(page.getByRole("navigation", { name: "Progreso del asistente" })).toBeVisible();
}

/** Carga en la primera zona libre y espera a que se lea. */
export async function cargar(page: Page, ...archivos: Archivo[]): Promise<void> {
  const entrada = page.locator('main input[type="file"][accept*=".xlsx"]').first();
  await entrada.setInputFiles(archivos as string[]);
  for (const archivo of archivos) {
    const nombre = typeof archivo === "string" ? archivo.split(/[\\/]/).pop()! : archivo.name;
    await expect(page.locator("main").getByText(nombre, { exact: true }).first()).toBeVisible();
  }
  await cabe(page);
}

export const boton = (page: Page, nombre: string | RegExp) =>
  page.getByRole("button", { name: nombre, exact: typeof nombre === "string" });

/** El botón de seguir, abajo, y el título del paso al que lleva. */
export async function seguir(page: Page, nombre: string, paso: string): Promise<void> {
  await page
    .getByRole("navigation", { name: "Acciones del paso" })
    .getByRole("button", { name: nombre, exact: true })
    .click();
  await enPaso(page, paso);
}

export async function enPaso(page: Page, paso: string): Promise<void> {
  await expect(page.getByRole("heading", { level: 2, name: paso, exact: true })).toBeVisible();
  await cabe(page);
}

/** Elige en un control de opciones, que en pantallas estrechas es un desplegable. Las que
 *  llevan una cuenta se buscan con una expresión regular. */
export async function elegir(page: Page, grupo: string, opcion: string | RegExp): Promise<void> {
  const desplegable = page.getByRole("combobox", { name: grupo, exact: true });
  const opciones = page.getByRole("radiogroup", { name: grupo, exact: true });
  await expect(desplegable.or(opciones)).toBeVisible();
  if (!(await desplegable.isVisible())) {
    const exact = typeof opcion === "string";
    await opciones.getByRole("radio", { name: opcion, exact }).click();
  } else if (typeof opcion === "string") {
    await desplegable.selectOption({ label: opcion });
  } else {
    const suya = desplegable.locator("option").filter({ hasText: opcion }).first();
    await desplegable.selectOption((await suya.getAttribute("value"))!);
  }
}

/** Que una opción de esos controles lleve esa cuenta: «Cruzadas 12». */
export async function conCuenta(page: Page, grupo: string, opcion: string, cuenta: number) {
  const control = page.getByLabel(grupo, { exact: true }).filter({ visible: true });
  await expect(control).toContainText(new RegExp(`${opcion}\\s*\\(?${cuenta}(?!\\d)`));
}

/** Que nada se salga a lo ancho: las tablas se desplazan dentro de su recuadro. */
export async function cabe(page: Page): Promise<void> {
  const [contenido, ventana] = await page.evaluate(() => [
    document.documentElement.scrollWidth,
    document.documentElement.clientWidth,
  ]);
  expect(contenido, "ancho de la página").toBeLessThanOrEqual(ventana);
}

export type Fila = (string | number | null)[];
export interface Libro {
  hojas: Record<string, Fila[]>;
  /** Las reglas de captura de cada hoja: celdas, tipo y opciones. */
  validaciones: Record<string, [string, string, string][]>;
}

/** Los valores de una columna, sin su nombre. */
export function columna(hoja: Fila[], nombre: string): Fila {
  const posicion = hoja[0].indexOf(nombre);
  expect(posicion, `columna ${nombre} en ${hoja[0]}`).toBeGreaterThanOrEqual(0);
  return hoja.slice(1).map((fila) => fila[posicion]);
}

/** Da clic y devuelve lo que trae el archivo que se descarga. */
export async function descargar<T = Libro>(
  page: Page,
  nombre: string | RegExp,
): Promise<{ nombre: string; contenido: T }> {
  const espera = page.waitForEvent("download");
  await boton(page, nombre).click();
  const descarga = await espera;
  const archivo = descarga.suggestedFilename();
  const texto = execFileSync(
    PYTHON,
    [join(import.meta.dirname, "leer.py"), await descarga.path(), archivo],
    { encoding: "utf-8" },
  );
  return { nombre: archivo, contenido: JSON.parse(texto) as T };
}

/** Guarda la configuración y la devuelve, lista para volver a cargarla. */
export async function guardarConfiguracion(page: Page) {
  await boton(page, "Guardar configuración").click();
  const espera = page.waitForEvent("download");
  await boton(page, "Guardar").click();
  const descarga = await espera;
  return { nombre: descarga.suggestedFilename(), ruta: await descarga.path() };
}

export const usarConfiguracion = (page: Page, ruta: string) =>
  page.locator('main input[type="file"][accept*=".json"]').first().setInputFiles({
    name: "guardada.crucefuzzy.json",
    mimeType: "application/json",
    buffer: readFileSync(ruta),
  });
