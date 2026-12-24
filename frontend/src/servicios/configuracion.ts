/** Configuraciones guardadas: armar el archivo, leerlo y combinar lo que el
 *  servidor resuelve. Decidir qué columna corresponde a cuál lo hace el
 *  servidor; aquí sólo se aplica. */

import { ErrorApi } from "./api";
import type {
  ArchivoConfiguracion,
  ColumnaResuelta,
  ConfiguracionEnUso,
} from "../tipos/configuracion";

const MAX_BYTES = 65_536;

/** «campo» o «campo:indice»: identifica un campo de la configuración. */
export function claveCampo(campo: string, indice: number | null): string {
  return indice === null ? campo : `${campo}:${indice}`;
}

export function buscarCampo(
  enUso: ConfiguracionEnUso | null,
  campo: string,
  indice: number | null = null,
): ColumnaResuelta | undefined {
  return enUso?.columnas.find((c) => c.campo === campo && c.indice === indice);
}

/** Las sugeridas de esos campos que todavía no se confirman. */
export function porConfirmar(
  enUso: ConfiguracionEnUso | null,
  campos: string[],
): ColumnaResuelta[] {
  if (!enUso) return [];
  return enUso.columnas.filter(
    (c) =>
      c.estado === "sugerida" &&
      campos.includes(c.campo) &&
      !enUso.confirmadas.includes(claveCampo(c.campo, c.indice)),
  );
}

/** Las columnas exactas que la configuración pedía, no están en el archivo y sobre
 *  las que nadie ha decidido. Al ser opcionales, sin esto se seguía sin ellas y se
 *  perdía sin querer lo que evita confundir a dos personas con el mismo nombre. */
export function exactasSinDecidir(
  enUso: ConfiguracionEnUso | null,
  campos: string[],
): ColumnaResuelta[] {
  if (!enUso) return [];
  return enUso.columnas.filter(
    (c) =>
      c.estado === "ausente" &&
      campos.includes(c.campo) &&
      c.campo.startsWith("columna_exacta") &&
      !enUso.confirmadas.includes(claveCampo(c.campo, c.indice)),
  );
}

/** Une una resolución nueva con la anterior. `aplicar` son sólo las que antes
 *  estaban pendientes (o no existían): un archivo que llega después no pisa
 *  lo que la persona ya eligió a mano en los demás campos. */
export function fusionarResolucion(
  anterior: ColumnaResuelta[],
  nueva: ColumnaResuelta[],
): { columnas: ColumnaResuelta[]; aplicar: ColumnaResuelta[] } {
  const previa = new Map(anterior.map((c) => [claveCampo(c.campo, c.indice), c]));
  const aplicar = nueva.filter((c) => {
    const antes = previa.get(claveCampo(c.campo, c.indice));
    return c.estado !== "pendiente" && (!antes || antes.estado === "pendiente");
  });
  return { columnas: nueva, aplicar };
}

/** Lo que una resolución propone para un campo: la columna si se encontró o
 *  se sugirió; `undefined` si no hay nada que aplicar. */
export function propuesta(columna: ColumnaResuelta | undefined): string | undefined {
  return columna && (columna.estado === "encontrada" || columna.estado === "sugerida")
    ? (columna.columna ?? undefined)
    : undefined;
}

/** Lee el archivo elegido. Quita la marca BOM que añade el Bloc de notas al
 *  guardar en «UTF-8 con BOM»; sin quitarla, `JSON.parse` falla. */
export async function leerArchivoConfiguracion(archivo: File): Promise<unknown> {
  if (archivo.size > MAX_BYTES) {
    throw new Error("El archivo es demasiado grande para ser una configuración.");
  }
  const texto = (await archivo.text()).replace(/^﻿/, "");
  try {
    return JSON.parse(texto);
  } catch {
    throw new Error("Este archivo no es una configuración de CruceFuzzy.");
  }
}

/** La forma de un nombre de columna sin mayúsculas, acentos, signos ni `_`:
 *  la misma que `configuraciones.forma_canonica` del servidor. Sirve para
 *  cruzar nombres que el servidor no empareja (las columnas excluidas). */
export function formaCanonica(nombre: string): string {
  return nombre
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/_/g, " ")
    // Los signos se cambian por un espacio, no se quitan: «MARÍA-JOSÉ» queda
    // «maria jose», como en el servidor.
    .replace(/[^\p{L}\p{N}\s]/gu, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** Fecha local de hoy como AAAA-MM-DD. */
export function hoy(): string {
  const fecha = new Date();
  const dos = (n: number) => String(n).padStart(2, "0");
  return `${fecha.getFullYear()}-${dos(fecha.getMonth() + 1)}-${dos(fecha.getDate())}`;
}

/** Descarga el archivo como «<nombre>.crucefuzzy.json». */
export function descargarConfiguracion(archivo: ArchivoConfiguracion): void {
  const nombre =
    (archivo.nombre ?? "configuracion").replace(/[\\/:*?"<>|]/g, "-").trim().slice(0, 80) ||
    "configuracion";
  const blob = new Blob([JSON.stringify(archivo, null, 2)], { type: "application/json" });
  const enlace = document.createElement("a");
  enlace.href = URL.createObjectURL(blob);
  enlace.download = `${nombre}.crucefuzzy.json`;
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
  setTimeout(() => URL.revokeObjectURL(enlace.href), 1000);
}

/** El mensaje de una falla al emparejar la configuración en uso con un archivo
 *  recién subido. Sin él la configuración se quedaba «pendiente» sin avisar. */
export function mensajeResolverConfiguracion(error: unknown): string {
  const queHacer =
    "Dé clic en «Dejar de usarla» y vuelva a cargarla para intentarlo de nuevo, o elija las columnas a mano.";
  if (error instanceof ErrorApi && error.codigo !== "SIN_CONEXION") {
    // El mensaje del servidor no siempre acaba en punto: sin él, «Dé clic…»
    // quedaría pegado a la frase anterior.
    const delServidor = error.message.trim();
    const conPunto = /[.!?…]$/.test(delServidor) ? delServidor : `${delServidor}.`;
    return `No se pudo aplicar la configuración a este archivo: ${conPunto} ${queHacer}`;
  }
  return `No se pudo aplicar la configuración a este archivo porque el servidor no respondió. ${queHacer}`;
}

/** El mensaje de una falla al cargar una configuración, en lenguaje llano. */
export function mensajeConfiguracion(error: unknown): string {
  if (error instanceof ErrorApi) {
    return error.codigo === "SIN_CONEXION"
      ? "No se pudo leer la configuración; vuelva a intentarlo."
      : error.message;
  }
  return error instanceof Error ? error.message : "No se pudo leer la configuración.";
}
