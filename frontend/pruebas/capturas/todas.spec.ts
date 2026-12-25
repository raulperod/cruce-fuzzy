/** Una imagen de cada pantalla, en claro, en oscuro y en celular, para mirarlas juntas
 *  después de un cambio de diseño: `npm run capturas`. No comprueba nada y no es parte de
 *  `npm run probar`. Se guardan en node_modules/.pruebas/capturas, o en la carpeta que diga
 *  la variable CAPTURAS. */

import { join } from "node:path";
import type { Page } from "@playwright/test";
import { abrir, boton, cargar, csv, ejemplo, elegir, expect, seguir, test } from "../comun";

const DESTINO =
  process.env.CAPTURAS ?? join(import.meta.dirname, "..", "..", "node_modules", ".pruebas", "capturas");
const CONTRASENA = process.env.PRUEBAS_CONTRASENA!;
let variante = "";
test.beforeEach(({}, info) => { variante = info.project.name; });
async function foto(page: Page, nombre: string, entera = true) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(450);
  await page.screenshot({ path: join(DESTINO, variante, `${nombre}.png`), fullPage: entera });
}

test("inicio", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "¿Qué quiere hacer?" })).toBeVisible();
  await foto(page, "inicio");
});

test("cruzar", async ({ page }) => {
  await abrir(page, "Cruzar dos archivos");
  await foto(page, "cruzar-1-vacio");
  await cargar(page, ejemplo("padron_ejemplo.csv"));
  await cargar(page, ejemplo("expedientes_ejemplo.xlsx"));
  await foto(page, "cruzar-1-cargado");
  await seguir(page, "Continuar", "Columnas a comparar");
  await foto(page, "cruzar-2-columnas");
  await boton(page, "Comparar otro dato").click();
  await foto(page, "cruzar-2-otro-dato");
  await boton(page, "Quitar el dato 2").click();
  await seguir(page, "Continuar", "Similitud");
  await foto(page, "cruzar-3-similitud");
  await boton(page, /^Opciones avanzadas/).click();
  await boton(page, "Añadir una abreviatura").click();
  await foto(page, "cruzar-3-avanzadas");
  await boton(page, "Quitar la abreviatura 1").click().catch(() => undefined);
  await seguir(page, "Ejecutar el cruce", "Resultado");
  await foto(page, "cruzar-4-resultado");
  await boton(page, "Revisar la fila 1").click();
  await foto(page, "cruzar-4-panel-revision", false);
  await page.keyboard.press("Escape");
  await boton(page, /^(Terminar|Borrar)/).click();
  await foto(page, "dialogo-terminar", false);
});

test("consolidar", async ({ page }) => {
  await abrir(page, "Consolidar un archivo base");
  await foto(page, "consolidar-1-vacio");
  await cargar(page, ejemplo("seguimiento_base.xlsx"));
  await foto(page, "consolidar-1-cargado");
  await seguir(page, "Continuar", "Archivos devueltos");
  await cargar(page, ejemplo("devuelto_juridico.xlsx"), ejemplo("devuelto_archivo.xlsx"));
  await foto(page, "consolidar-2-devueltos");
  await seguir(page, "Continuar", "Columnas");
  await foto(page, "consolidar-3-columnas");
  await seguir(page, "Calcular los cambios", "Revisar y aplicar");
  await foto(page, "consolidar-4-informe");
  await boton(page, "Tomar todo de devuelto_archivo.xlsx").click();
  await boton(page, "Aplicar 11 cambios").click();
  await foto(page, "consolidar-4-confirmar", false);
  await page.getByRole("dialog").getByRole("button", { name: "Aplicar" }).click();
  await expect(boton(page, "Descargar con formato")).toBeVisible();
  await foto(page, "consolidar-4-aplicado");
});

test("separar", async ({ page }) => {
  await abrir(page, "Separar un archivo");
  await foto(page, "separar-1-vacio");
  await cargar(page, ejemplo("seguimiento_base.xlsx"));
  await seguir(page, "Continuar", "Separar");
  await page.getByRole("combobox", { name: "Columna", exact: true }).selectOption({ index: 1 });
  await foto(page, "separar-2-separar");
});

test("duplicados", async ({ page }) => {
  await abrir(page, "Encontrar duplicados");
  await cargar(page, ejemplo("padron_con_duplicados.xlsx"));
  await foto(page, "duplicados-1-archivo");
  await seguir(page, "Continuar", "Columnas");
  await page.getByLabel("Columna a comparar").selectOption("NOMBRE");
  await foto(page, "duplicados-2-columnas");
  await seguir(page, "Continuar", "Similitud");
  await foto(page, "duplicados-3-similitud");
  await seguir(page, "Buscar duplicados", "Resultado");
  await foto(page, "duplicados-4-resultado");
  await elegir(page, "Qué descargar", "Archivo depurado");
  await foto(page, "duplicados-4-depurado");
});

test("comparar", async ({ page }) => {
  await abrir(page, "Comparar dos versiones");
  await cargar(page, ejemplo("version_original.xlsx"));
  await cargar(page, ejemplo("version_devuelta.xlsx"));
  await foto(page, "comparar-1-archivos");
  await seguir(page, "Continuar", "Clave y columnas");
  await foto(page, "comparar-2-clave");
  await seguir(page, "Comparar", "Diferencias");
  await foto(page, "comparar-3-diferencias");
});

test("unir", async ({ page }) => {
  await abrir(page, "Unir varios archivos");
  await cargar(page, ejemplo("partes_union/parte_1_juridico.xlsx"), ejemplo("partes_union/parte_2_archivo.csv"), ejemplo("partes_union/parte_3_archivo.xlsx"));
  await foto(page, "unir-1-archivos");
  await seguir(page, "Continuar", "Columnas");
  await foto(page, "unir-2-columnas");
  await seguir(page, "Unir los archivos", "Resultado");
  await foto(page, "unir-3-resultado");
});

test("limpiar", async ({ page }) => {
  await abrir(page, "Limpiar columnas");
  await cargar(page, ejemplo("padron_sucio.xlsx"));
  await foto(page, "limpiar-1-archivo");
  await seguir(page, "Continuar", "Columnas");
  await page.getByRole("checkbox", { name: "NOMBRE" }).check();
  await foto(page, "limpiar-2-columnas");
  await seguir(page, "Continuar", "Resultado");
  await foto(page, "limpiar-3-resultado");
  await boton(page, "Generar archivo limpio").click();
  await expect(boton(page, "Descargar el archivo limpio")).toBeVisible();
  await foto(page, "limpiar-3-generado");
});

test("revisar", async ({ page }) => {
  await abrir(page, "Revisar un archivo");
  await cargar(page, csv("altas.csv", "NOMBRE,CORREO", "Ana,ana@example.com", "Luis,luis@", ",x@example.com"));
  await foto(page, "revisar-1-archivo");
  await seguir(page, "Continuar", "Qué revisar");
  await page.getByLabel("Revisión de CORREO").selectOption("Correo");
  await page.getByRole("group", { name: "Qué revisar en NOMBRE" }).getByLabel("Obligatoria").check();
  await foto(page, "revisar-2-que-revisar");
  await seguir(page, "Revisar el archivo", "Problemas");
  await foto(page, "revisar-3-problemas");
});

test("reglas", async ({ page }) => {
  await abrir(page, "Poner reglas de captura");
  await cargar(page, ejemplo("seguimiento_base.xlsx"));
  await foto(page, "reglas-1-archivo");
  await seguir(page, "Continuar", "Reglas");
  await foto(page, "reglas-2-vacio");
  await page.getByLabel("Agregar reglas a otra columna").selectOption("ESTATUS");
  await boton(page, "Agregar columna").click();
  await boton(page, "Agregar regla de valores").click();
  await page.getByLabel("Opciones permitidas (una por línea)").fill("Pendiente\nConcluido");
  await foto(page, "reglas-2-regla");
  await seguir(page, "Continuar", "Resultado");
  await foto(page, "reglas-3-resultado");
});

test("error", async ({ page }) => {
  await abrir(page, "Encontrar duplicados");
  await page.locator('main input[type="file"]').first().setInputFiles({ name: "roto.xlsx", mimeType: "application/octet-stream", buffer: Buffer.from("no es un libro") });
  await expect(page.getByRole("alert")).toBeVisible();
  await foto(page, "error-archivo");
});

test("acceso", async ({ page }) => {
  test.setTimeout(60_000);
  const raiz = "http://127.0.0.1:8124/";
  await page.goto(raiz);
  await expect(page.getByLabel("Usuario")).toBeVisible();
  await foto(page, "acceso-entrar");
  await page.getByLabel("Usuario").fill("jefa");
  await page.getByLabel("Contraseña", { exact: true }).fill(CONTRASENA);
  await boton(page, "Entrar").click();
  const menu = page.locator('button[aria-haspopup="menu"]');
  await menu.click();
  await foto(page, "acceso-menu", false);
  const ir = async (nombre: RegExp) => {
    if (!(await page.getByRole("menu").isVisible())) await menu.click();
    await page.getByRole("menuitem", { name: nombre }).click();
  };
  await ir(/^Usuarios/);
  await expect(page.locator("main")).toContainText("capturista");
  await foto(page, "acceso-usuarios");
  await ir(/^Actividad/);
  await expect(page.locator("main")).toContainText("jefa");
  await foto(page, "acceso-actividad");
  await ir(/^Estado/);
  await expect(page.getByText("No hay ningún trabajo en marcha")).toBeVisible();
  await foto(page, "acceso-estado");
  await ir(/ontraseña/);
  await expect(page.getByRole("heading", { name: "Cambiar la contraseña" })).toBeVisible();
  await foto(page, "acceso-contrasena");
});
