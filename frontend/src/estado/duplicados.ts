/** Estado del asistente «Encontrar duplicados» y su reductor. */

import type { Algoritmo, InfoArchivo, OpcionesNormalizacion, Progreso } from "../tipos/api";
import type { ColumnaResuelta, ConfiguracionEnUso } from "../tipos/configuracion";
import type { FiltroDuplicados, ResumenDuplicados } from "../tipos/duplicados";
import {
  exactasSinDecidir,
  fusionarResolucion,
  porConfirmar,
  propuesta,
} from "../servicios/configuracion";

export type Paso = 1 | 2 | 3 | 4;

export const PASOS: { numero: Paso; titulo: string }[] = [
  { numero: 1, titulo: "Cargar archivo" },
  { numero: 2, titulo: "Columnas" },
  { numero: 3, titulo: "Similitud" },
  { numero: 4, titulo: "Resultado" },
];

/** Campos de la configuración que hay que confirmar si llegan sugeridos. */
export const CAMPOS_DUPLICADOS = ["columna", "columna_exacta"];

export interface EstadoDuplicados {
  paso: Paso;
  sesion: string | null;
  archivo: InfoArchivo | null;
  /** La que se compara por parecido. */
  columna: string | null;
  /** Opcional: la que además tiene que coincidir exacta. */
  columnaExacta: string | null;
  umbral: number;
  algoritmo: Algoritmo;
  normalizacion: OpcionesNormalizacion;
  idTarea: string | null;
  progreso: Progreso | null;
  aviso: string | null;
  resumen: ResumenDuplicados | null;
  filtro: FiltroDuplicados;
  /** El resultado actual ya se descargó: terminar no pierde nada. */
  descargado: boolean;
  configuracion: ConfiguracionEnUso | null;
  error: string | null;
}

export const estadoInicial: EstadoDuplicados = {
  paso: 1,
  sesion: null,
  archivo: null,
  columna: null,
  columnaExacta: null,
  // Más alto que el del cruce: aquí un falso duplicado junta a dos personas
  // distintas del mismo archivo.
  umbral: 90,
  algoritmo: "token_sort_ratio",
  normalizacion: {
    minusculas: true,
    quitar_acentos: true,
    colapsar_espacios: true,
    quitar_puntuacion: true,
  },
  idTarea: null,
  progreso: null,
  aviso: null,
  resumen: null,
  filtro: "todos",
  descargado: false,
  configuracion: null,
  error: null,
};

export type Accion =
  | { tipo: "sesion"; valor: string }
  | { tipo: "archivo"; valor: InfoArchivo | null }
  | { tipo: "columna"; valor: string | null }
  | { tipo: "columnaExacta"; valor: string | null }
  | { tipo: "umbral"; valor: number }
  | { tipo: "algoritmo"; valor: Algoritmo }
  | { tipo: "normalizacion"; clave: keyof OpcionesNormalizacion; valor: boolean }
  | { tipo: "lanzado"; idTarea: string; aviso: string | null }
  | { tipo: "progreso"; valor: Progreso }
  | { tipo: "cancelado" }
  /** Ya no hay búsqueda que esperar (no existe, o se dejó de esperar): se suelta. */
  | { tipo: "tareaPerdida"; mensaje: string }
  | { tipo: "resumen"; valor: ResumenDuplicados }
  | { tipo: "filtro"; valor: FiltroDuplicados }
  | { tipo: "descargado" }
  | {
      tipo: "configuracionCargada";
      valor: ConfiguracionEnUso;
      /** Las opciones ya validadas por el servidor (con sus valores por defecto). */
      opciones: Record<string, unknown>;
    }
  | { tipo: "configuracionResuelta"; columnas: ColumnaResuelta[] }
  | { tipo: "confirmarSugerencia"; clave: string }
  | { tipo: "quitarConfiguracion" }
  | { tipo: "paso"; valor: Paso }
  | { tipo: "error"; valor: string | null };

/** Cualquier cambio de archivo, columnas u opciones deja el resultado
 *  anterior sin valor: se quita, para no descargar uno de otros ajustes. */
function sinResultado(): Partial<EstadoDuplicados> {
  return {
    idTarea: null,
    progreso: null,
    aviso: null,
    resumen: null,
    filtro: "todos",
    descargado: false,
  };
}

export function reductor(estado: EstadoDuplicados, accion: Accion): EstadoDuplicados {
  switch (accion.tipo) {
    case "sesion":
      return { ...estado, sesion: accion.valor };

    case "archivo":
      return {
        ...estado,
        ...sinResultado(),
        archivo: accion.valor,
        configuracion: olvidarArchivo(estado.configuracion),
        columna: null,
        columnaExacta: null,
        error: null,
      };

    case "columna":
      return {
        ...estado,
        ...sinResultado(),
        // Elegir a mano cuenta como confirmar lo que se hubiera sugerido.
        configuracion: confirmar(estado.configuracion, "columna"),
        columna: accion.valor,
        columnaExacta: accion.valor === estado.columnaExacta ? null : estado.columnaExacta,
      };

    case "columnaExacta":
      return {
        ...estado,
        ...sinResultado(),
        configuracion: confirmar(estado.configuracion, "columna_exacta"),
        columnaExacta: accion.valor,
      };

    case "umbral":
      return { ...estado, ...sinResultado(), umbral: accion.valor };

    case "algoritmo":
      return { ...estado, ...sinResultado(), algoritmo: accion.valor };

    case "normalizacion":
      return {
        ...estado,
        ...sinResultado(),
        normalizacion: { ...estado.normalizacion, [accion.clave]: accion.valor },
      };

    case "lanzado":
      return {
        ...estado,
        ...sinResultado(),
        idTarea: accion.idTarea,
        aviso: accion.aviso,
        error: null,
      };

    case "progreso":
      // Si el sondeo vuelve a responder, el aviso de una falla pasajera sobra.
      return {
        ...estado,
        progreso: accion.valor,
        error: accion.valor.estado === "error" ? estado.error : null,
      };

    case "cancelado":
      // Parar no es un error: se vuelve a los ajustes tal y como estaban.
      return { ...estado, ...sinResultado(), error: null };

    case "tareaPerdida":
      return { ...estado, ...sinResultado(), error: accion.mensaje };

    case "resumen":
      return {
        ...estado,
        resumen: accion.valor,
        error: null,
        descargado: false,
        filtro: "todos",
        paso: 4,
      };

    case "filtro":
      return { ...estado, filtro: accion.valor };

    case "descargado":
      return { ...estado, descargado: true };

    case "configuracionCargada": {
      // Del servidor y no del archivo crudo: un archivo editado a mano puede
      // omitir campos o traer valores como texto.
      const opciones = accion.opciones as {
        umbral: number;
        algoritmo: Algoritmo;
        normalizacion: OpcionesNormalizacion;
      };
      return {
        ...estado,
        ...sinResultado(),
        configuracion: accion.valor,
        // Si la configuración lleva columna exacta, la pone al resolverse; si no, la
        // que hubiera exigiría algo que ella no pide.
        columnaExacta: null,
        umbral: opciones.umbral,
        algoritmo: opciones.algoritmo,
        normalizacion: opciones.normalizacion,
      };
    }

    case "configuracionResuelta": {
      if (!estado.configuracion) return estado;
      const { columnas, aplicar } = fusionarResolucion(
        estado.configuracion.columnas,
        accion.columnas,
      );
      const siguiente: EstadoDuplicados = {
        ...estado,
        configuracion: { ...estado.configuracion, columnas },
      };
      const columna = propuesta(aplicar.find((c) => c.campo === "columna"));
      const exacta = propuesta(aplicar.find((c) => c.campo === "columna_exacta"));
      if (columna !== undefined || exacta !== undefined) Object.assign(siguiente, sinResultado());
      if (columna !== undefined) siguiente.columna = columna;
      if (exacta !== undefined) siguiente.columnaExacta = exacta;
      // Si la comparada propuesta es la que ya estaba como exacta, la exacta
      // se quita: el servidor rechaza que sean la misma.
      if (siguiente.columnaExacta === siguiente.columna) siguiente.columnaExacta = null;
      return siguiente;
    }

    case "confirmarSugerencia":
      return { ...estado, configuracion: confirmar(estado.configuracion, accion.clave) };

    case "quitarConfiguracion":
      return { ...estado, configuracion: null };

    case "paso":
      return { ...estado, paso: accion.valor, error: null };

    case "error":
      return { ...estado, error: accion.valor };
  }
}

/** La búsqueda está lanzada y todavía no terminó. Mientras tanto no se puede
 *  lanzar otra ni salir del paso, aunque el sondeo esté fallando: la tarea
 *  sigue en el servidor. Se suelta al terminar, al cancelarla o al perderla. */
export function enMarcha(estado: EstadoDuplicados): boolean {
  return Boolean(estado.idTarea) && !estado.resumen && estado.progreso?.estado !== "error";
}

/** Indica si se puede avanzar desde el paso indicado. */
export function puedeAvanzar(estado: EstadoDuplicados, paso: Paso): boolean {
  switch (paso) {
    case 1:
      return Boolean(estado.archivo);
    case 2:
      return (
        Boolean(estado.columna) &&
        porConfirmar(estado.configuracion, CAMPOS_DUPLICADOS).length === 0 &&
        exactasSinDecidir(estado.configuracion, CAMPOS_DUPLICADOS).length === 0
      );
    case 3:
      return Boolean(estado.resumen);
    case 4:
      return false;
  }
}

function confirmar(
  configuracion: ConfiguracionEnUso | null,
  clave: string,
): ConfiguracionEnUso | null {
  if (!configuracion || configuracion.confirmadas.includes(clave)) return configuracion;
  return { ...configuracion, confirmadas: [...configuracion.confirmadas, clave] };
}

/** Un archivo nuevo (u otra hoja) deja pendientes todos los campos: la
 *  configuración se le vuelve a aplicar a él, sin dar nada por confirmado. */
function olvidarArchivo(configuracion: ConfiguracionEnUso | null): ConfiguracionEnUso | null {
  if (!configuracion) return configuracion;
  return {
    ...configuracion,
    columnas: configuracion.columnas.map((c) => ({
      ...c,
      estado: "pendiente",
      columna: null,
      parecido: null,
    })),
    confirmadas: [],
  };
}
