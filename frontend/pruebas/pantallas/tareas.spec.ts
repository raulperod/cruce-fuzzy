/** Las nueve tareas, de cargar el archivo a leer lo que se descarga. Se recorren también al
 *  ancho de un celular (proyecto «celular»): cada paso comprueba que nada se salga. */

import {
  abrir,
  boton,
  cabe,
  cargar,
  columna,
  conCuenta,
  csv,
  descargar,
  ejemplo,
  elegir,
  enPaso,
  expect,
  guardarConfiguracion,
  seguir,
  test,
  usarConfiguracion,
  type Libro,
} from "../comun";

test("cruzar dos archivos", async ({ page }) => {
  await abrir(page, "Cruzar dos archivos");
  await cargar(page, ejemplo("padron_ejemplo.csv"));
  await cargar(page, ejemplo("expedientes_ejemplo.xlsx"));
  await seguir(page, "Continuar", "Columnas a comparar");
  // Se proponen solas por el parecido de sus nombres.
  await expect(page.getByRole("combobox", { name: "Dato principal", exact: true }).first()).toHaveValue("NOMBRE");
  await expect(page.getByRole("combobox", { name: "Dato principal", exact: true }).last()).toHaveValue("NOMBRE COMPLETO");
  await seguir(page, "Continuar", "Similitud");
  await seguir(page, "Ejecutar el cruce", "Resultado");
  await conCuenta(page, "Filtrar filas", "Cruzadas", 12);
  await expect(page.getByLabel("Filtrar filas").getByText(/Faltó un dato/)).toHaveCount(0);

  const { contenido } = await descargar(page, "Descargar .xlsx");
  const hoja = Object.values(contenido.hojas)[0];
  expect(hoja).toHaveLength(16);
  const nombres = columna(hoja, "NOMBRE");
  const expedientes = columna(hoja, "EXPEDIENTE");
  expect(expedientes[nombres.indexOf("José Pérez Muñoz")]).toBe("EXP-2026-001");
  expect(expedientes[nombres.indexOf("Luis Ramírez Ortiz")]).toBeNull();
});

test("cruzar: dejar una fila sin pareja a mano llega a la descarga", async ({ page }) => {
  await abrir(page, "Cruzar dos archivos");
  await cargar(page, ejemplo("padron_ejemplo.csv"));
  await cargar(page, ejemplo("expedientes_ejemplo.xlsx"));
  await seguir(page, "Continuar", "Columnas a comparar");
  await seguir(page, "Continuar", "Similitud");
  await seguir(page, "Ejecutar el cruce", "Resultado");
  await boton(page, "Revisar la fila 1").click();
  await boton(page, "Dejar sin pareja").click();
  await page.getByRole("dialog").getByRole("button", { name: "Cerrar" }).click();
  await conCuenta(page, "Filtrar filas", "Cruzadas", 11);
  const { contenido } = await descargar(page, "Descargar .xlsx");
  const hoja = Object.values(contenido.hojas)[0];
  expect(columna(hoja, "EXPEDIENTE")[0]).toBeNull();
});

// Con su cuenta al lado, que en el desplegable va entre paréntesis.
const FALTO = /^Faltó un dato/;
const TODAS = /^Todas/;
const PERSONAS_A = csv(
  "personas.csv",
  "PATERNO,NOMBRES,DOMICILIO,FECHA",
  "Ruiz,Ana,Calle Roble 10,01/02/1990",
  "Gil,Luis,,05/06/1985",
);
const PERSONAS_B = csv(
  "registro.csv",
  "COMPLETO,CALLE,COLONIA,FECHA,CLAVE",
  "Ana Ruiz,Av. Hidalgo 900,Norte,01/02/1990,1",
  "Ana Ruiz,C. Roble 10,,01/02/1990,2",
  "Luis Gil,Juárez 4,Sur,05/06/1985,3",
);

test("cruzar por varias columnas, cada una con su importancia", async ({ page }) => {
  await abrir(page, "Cruzar dos archivos");
  await cargar(page, PERSONAS_A);
  await cargar(page, PERSONAS_B);
  await seguir(page, "Continuar", "Columnas a comparar");
  await page.getByRole("combobox", { name: "Dato principal", exact: true }).first().selectOption("PATERNO");
  await page.getByRole("combobox", { name: "Dato principal", exact: true }).last().selectOption("COMPLETO");
  await boton(page, "Unir otra columna al dato principal del Archivo A").click();
  // Sin elegirla no se sigue: se cruzaría con menos de lo que se ve.
  await expect(boton(page, "Continuar")).toBeDisabled();
  await page.getByLabel("Unida 1 al dato principal del Archivo A").selectOption("NOMBRES");

  await boton(page, "Comparar otro dato").click();
  const deA = page.getByLabel("Dato 2, del Archivo A", { exact: true });
  const deB = page.getByLabel("Dato 2, del Archivo B", { exact: true });
  await expect(deA).toBeFocused();
  await deA.selectOption("FECHA");
  await expect(page.getByText("Dos fechas distintas se escriben casi igual")).toBeVisible();
  await deA.selectOption("DOMICILIO");
  await expect(page.getByText("Dos fechas distintas se escriben casi igual")).toHaveCount(0);
  await deB.selectOption("CALLE");
  await boton(page, "Unir otra columna al dato 2 del Archivo B").click();
  await page.getByLabel("Unida 1 al dato 2 del Archivo B").selectOption("COLONIA");
  await expect(page.getByText("PATERNO 67 % · DOMICILIO 33 %")).toBeVisible();
  await elegir(page, "Importancia del dato 2", "Alta");
  await expect(page.getByText("PATERNO 57 % · DOMICILIO 43 %")).toBeVisible();
  await enPaso(page, "Columnas a comparar");

  await boton(page, "Quitar el dato 2").click();
  await expect(boton(page, "Comparar otro dato")).toBeFocused();
  await boton(page, "Comparar otro dato").click();
  await deA.selectOption("DOMICILIO");
  await deB.selectOption("CALLE");
  await seguir(page, "Continuar", "Similitud");
  await expect(page.getByText("PATERNO + NOMBRES")).toBeVisible();
  await seguir(page, "Ejecutar el cruce", "Resultado");

  // El parecido de cada dato, y el que faltó.
  const tabla = page.locator("main table").first();
  await expect(tabla.getByText(/^PATERNO 100 · DOMICILIO \d\d$/)).toBeVisible();
  await expect(tabla.getByText("PATERNO 100 · DOMICILIO: faltó")).toBeVisible();
  await conCuenta(page, "Filtrar filas", "Faltó un dato", 1);
  await elegir(page, "Filtrar filas", FALTO);
  await expect(tabla.getByRole("row")).toHaveCount(2);
  await cabe(page);
  await elegir(page, "Filtrar filas", TODAS);
  await expect(tabla.getByRole("row")).toHaveCount(3);

  // Revisando, se busca también por el domicilio, y la elegida lleva los suyos.
  await boton(page, "Revisar la fila 1").click();
  const panel = page.getByRole("dialog");
  await expect(panel.getByText("PATERNO + NOMBRES, del Archivo A")).toBeVisible();
  await panel.getByRole("searchbox").fill("hidalgo");
  await expect(panel.getByRole("listitem")).toHaveCount(1);
  await expect(panel.getByRole("listitem").getByText(/^PATERNO 100 · DOMICILIO \d\d?$/)).toBeVisible();
  await panel.getByRole("button", { name: /^Usar ésta/ }).click();
  await panel.getByRole("button", { name: "Cerrar" }).click();
  await expect(tabla.getByText("Cambiada a mano")).toBeVisible();

  await page.getByText("Ver los nombres de las columnas").click();
  await expect(page.getByText("PARECIDO_PATERNO")).toBeVisible();
  const { contenido } = await descargar(page, "Descargar .xlsx");
  const hoja = Object.values(contenido.hojas)[0];
  expect(columna(hoja, "CLAVE").map(String)).toEqual(["1", "3"]);
  expect(columna(hoja, "PARECIDO_PATERNO")).toEqual([100, 100]);
  expect(columna(hoja, "PARECIDO_DOMICILIO")[1]).toBeNull();
  expect(columna(hoja, "DATOS_COMPARADOS")).toEqual(["2 de 2", "1 de 2"]);

  const guardada = await guardarConfiguracion(page);
  await page.evaluate(() => sessionStorage.clear());
  await abrir(page, "Cruzar dos archivos");
  await usarConfiguracion(page, guardada.ruta);
  await cargar(page, PERSONAS_A);
  await cargar(page, PERSONAS_B);
  await seguir(page, "Continuar", "Columnas a comparar");
  await expect(page.getByLabel("Unida 1 al dato principal del Archivo A")).toHaveValue("NOMBRES");
  await expect(page.getByText("PATERNO 67 % · DOMICILIO 33 %")).toBeVisible();
  await expect(deB).toHaveValue("CALLE");
  await seguir(page, "Continuar", "Similitud");
  await seguir(page, "Ejecutar el cruce", "Resultado");
});

test("consolidar un archivo base", async ({ page }) => {
  await abrir(page, "Consolidar un archivo base");
  await cargar(page, ejemplo("seguimiento_base.xlsx"));
  await seguir(page, "Continuar", "Archivos devueltos");
  await cargar(page, ejemplo("devuelto_juridico.xlsx"), ejemplo("devuelto_archivo.xlsx"));
  await seguir(page, "Continuar", "Columnas");
  await seguir(page, "Calcular los cambios", "Revisar y aplicar");
  // Dos personas llenaron distinto las mismas dos celdas: sin decidir, no se aplican.
  await expect(boton(page, "Aplicar 9 cambios")).toBeVisible();
  await boton(page, "Tomar todo de devuelto_archivo.xlsx").click();
  await boton(page, "Aplicar 11 cambios").click();
  await page.getByRole("dialog").getByRole("button", { name: "Aplicar" }).click();
  const { contenido } = await descargar(page, "Descargar con formato");
  const base = contenido.hojas.Seguimiento;
  expect(base).toHaveLength(9);
  expect(base[1]).toEqual([
    "EXP-0001",
    "Solicitud de información",
    "Jurídico",
    "Lic. Ana Beltrán",
    "Concluido",
  ]);
  // El conflicto quedó como se decidió, y no con lo del otro archivo.
  expect(columna(base, "FOLIO")[3]).toBe("EXP-0004");
  expect(columna(base, "RESPONSABLE")[3]).toBe("C. Rosa Iñiguez");
});

test("separar un archivo", async ({ page }) => {
  await abrir(page, "Separar un archivo");
  await cargar(page, ejemplo("seguimiento_base.xlsx"));
  await seguir(page, "Continuar", "Separar");
  await page.getByRole("combobox", { name: "Columna", exact: true }).selectOption({ index: 1 });
  const { nombre, contenido } = await descargar<Record<string, Libro>>(
    page,
    "Separar y descargar",
  );
  expect(nombre).toMatch(/\.zip$/);
  const libros = Object.values(contenido);
  expect(libros).toHaveLength(3);
  // Cada archivo lleva un solo valor, y entre todos están las ocho filas.
  const filas = libros.map((libro) => columna(libro.hojas.Seguimiento, "AREA ASIGNADA"));
  expect(filas.map((valores) => new Set(valores).size)).toEqual([1, 1, 1]);
  expect(filas.flat()).toHaveLength(8);
});

test("encontrar duplicados y descargar el archivo depurado", async ({ page }) => {
  await abrir(page, "Encontrar duplicados");
  await cargar(page, ejemplo("padron_con_duplicados.xlsx"));
  await seguir(page, "Continuar", "Columnas");
  await page.getByLabel("Columna a comparar").selectOption("NOMBRE");
  await seguir(page, "Continuar", "Similitud");
  await seguir(page, "Buscar duplicados", "Resultado");
  await expect(page.getByText("Se quitarán 4 de 21 filas; quedan 17.")).toBeVisible();
  await elegir(page, "Qué descargar", "Archivo depurado");
  const { contenido } = await descargar(page, "Descargar .xlsx");
  expect(Object.values(contenido.hojas)[0]).toHaveLength(18);
});

test("comparar dos versiones", async ({ page }) => {
  await abrir(page, "Comparar dos versiones");
  await cargar(page, ejemplo("version_original.xlsx"));
  await cargar(page, ejemplo("version_devuelta.xlsx"));
  await seguir(page, "Continuar", "Clave y columnas");
  await seguir(page, "Comparar", "Diferencias");
  await conCuenta(page, "Qué ver", "Cambios", 5);
  const { contenido } = await descargar(page, "Descargar el informe");
  expect(contenido.hojas.Cambios).toHaveLength(6);
});

test("unir varios archivos", async ({ page }) => {
  await abrir(page, "Unir varios archivos");
  await cargar(
    page,
    ejemplo("partes_union/parte_1_juridico.xlsx"),
    ejemplo("partes_union/parte_2_archivo.csv"),
    ejemplo("partes_union/parte_3_archivo.xlsx"),
  );
  await seguir(page, "Continuar", "Columnas");
  await seguir(page, "Unir los archivos", "Resultado");
  const { contenido } = await descargar(page, "Descargar");
  const hoja = contenido.hojas.Seguimiento;
  expect(hoja).toHaveLength(16);
  // La parte 3 trae las columnas en otro orden: se emparejan por su nombre.
  expect(columna(hoja, "FOLIO")[9]).toBe("EXP-010");
  expect(columna(hoja, "ARCHIVO")[9]).toBe("parte_3_archivo.xlsx");
});

test("limpiar columnas", async ({ page }) => {
  await abrir(page, "Limpiar columnas");
  await cargar(page, ejemplo("padron_sucio.xlsx"));
  await seguir(page, "Continuar", "Columnas");
  await page.getByRole("checkbox", { name: "NOMBRE" }).check();
  await elegir(page, "Mayúsculas de NOMBRE", "Tipo Título");
  await seguir(page, "Continuar", "Resultado");
  await boton(page, "Generar archivo limpio").click();
  const { contenido } = await descargar(page, "Descargar el archivo limpio");
  const hoja = Object.values(contenido.hojas)[0];
  expect(columna(hoja, "NOMBRE").slice(0, 2)).toEqual(["Juan de la Cruz", "María-José Núñez"]);
  // Lo que no se pidió limpiar queda igual, con su espacio de más.
  expect(columna(hoja, "MUNICIPIO")[1]).toBe("Cajeme  ");
});

test("revisar un archivo", async ({ page }) => {
  await abrir(page, "Revisar un archivo");
  await cargar(page, csv("altas.csv", "NOMBRE,CORREO", "Ana,ana@example.com", "Luis,luis@", ",x@example.com"));
  await seguir(page, "Continuar", "Qué revisar");
  await page.getByLabel("Revisión de CORREO").selectOption("Correo");
  await page
    .getByRole("group", { name: "Qué revisar en NOMBRE" })
    .getByLabel("Obligatoria")
    .check();
  await seguir(page, "Revisar el archivo", "Problemas");
  const { contenido } = await descargar(page, /^Descargar/);
  // El correo a medias y el nombre que falta; nada de la fila correcta.
  const lista = JSON.stringify(contenido.hojas);
  expect(lista).toContain("luis@");
  expect(lista).not.toContain("ana@example.com");
});

test("poner reglas de captura", async ({ page }) => {
  await abrir(page, "Poner reglas de captura");
  await cargar(page, ejemplo("seguimiento_base.xlsx"));
  await seguir(page, "Continuar", "Reglas");
  await page.getByLabel("Agregar reglas a otra columna").selectOption("ESTATUS");
  await boton(page, "Agregar columna").click();
  await boton(page, "Agregar regla de valores").click();
  await page.getByLabel("Opciones permitidas (una por línea)").fill("Pendiente\nConcluido");
  await seguir(page, "Continuar", "Resultado");
  const { contenido } = await descargar(page, "Descargar el archivo con reglas");
  const [regla] = contenido.validaciones.Seguimiento;
  expect(regla[0]).toMatch(/^E2/);
  expect(regla[1]).toBe("list");
  await enPaso(page, "Resultado");
});
