/** Consolidar: lo que se decide a mano y lo que falló al subir no se pierde. */

import { expect, test } from "@playwright/test";

import {
  type AccionConsolidar,
  type EstadoConsolidar,
  estadoInicialConsolidar,
  puedeAvanzarConsolidar,
  reductorConsolidar,
} from "../../src/estado/consolidacion";

const con = (cambios: Partial<EstadoConsolidar>, ...acciones: AccionConsolidar[]) =>
  acciones.reduce(reductorConsolidar, { ...estadoInicialConsolidar, ...cambios });

test("elegir el valor de un conflicto desmarcado vuelve a marcarlo", () => {
  const estado = con(
    { exclusiones: new Set(["3|ZONA", "4|ZONA"]) },
    { tipo: "resolverConflicto", identificador: "4|ZONA", origen: "uno" },
  );
  expect([...estado.exclusiones]).toEqual(["3|ZONA"]);
  expect(estado.conflictos).toEqual({ "4|ZONA": "uno" });
});

test("la falla de un archivo sigue ahí aunque otro termine de subir", () => {
  const estado = con(
    {},
    { tipo: "fallaCarga", archivo: "malo.xlsx", mensaje: "No se pudo leer." },
    { tipo: "aportaciones", valor: [] },
  );
  expect(estado.fallasCarga).toEqual({ "malo.xlsx": "No se pudo leer." });
  const cerrada = reductorConsolidar(estado, {
    tipo: "fallaCarga",
    archivo: "malo.xlsx",
    mensaje: null,
  });
  expect(cerrada.fallasCarga).toEqual({});
});

test("una columna marcada sin origen no deja calcular", () => {
  const listo = {
    claveBase: "FOLIO",
    claveAportacion: "FOLIO",
    parejas: [{ destino: "ZONA", origen: "ZONA" }],
  };
  expect(puedeAvanzarConsolidar(con(listo), 3)).toBe(true);
  const falta = con({ ...listo, parejas: [...listo.parejas, { destino: "ÁREA", origen: "" }] });
  expect(puedeAvanzarConsolidar(falta, 3)).toBe(false);
});
