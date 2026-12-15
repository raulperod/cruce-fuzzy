/** Estado del asistente «Comparar dos versiones» y su reductor. */

import type { InfoArchivo, Progreso, Ranura } from "../tipos/api";
import type {
  RespuestaColumnasComparacion,
  ResumenComparacion,
  VistaComparacion,
} from "../tipos/comparacion";
import type { ColumnaResuelta, ConfiguracionEnUso } from "../tipos/configuracion";
import type { OpcionesClave } from "../tipos/consolidacion";
import {
  formaCanonica,
  fusionarResolucion,
  porConfirmar,
  propuesta,
} from "../servicios/configuracion";

export type Paso = 1 | 2 | 3;

export const PASOS: { numero: Paso; titulo: string }[] = [
  { numero: 1, titulo: "Archivos" },
  { numero: 2, titulo: "Clave y columnas" },
  { numero: 3, titulo: "Diferencias" },
];

/** Campos de la configuración que hay que confirmar si llegan sugeridos. */
export const CAMPOS_COMPARAR = ["columna_clave_original", "columna_clave_nueva"];

export interface EstadoComparar {
  paso: Paso;
  sesion: string | null;
  /** «a»: la versión original; «b»: la nueva. */
  archivos: Record<Ranura, InfoArchivo | null>;
  columnas: RespuestaColumnasComparacion | null;
  claveOriginal: string | null;
  claveNueva: string | null;
  opcionesClave: OpcionesClave;
  /** Nombres de la versión original que no se comparan. */
  excluidas: string[];
  /** Las que traía la configuración en uso, por aplicar cuando lleguen las
   *  columnas (se cruzan por la forma del nombre, nunca por parecido). */
  excluidasConfiguracion: string[] | null;
  idTarea: string | null;
  progreso: Progreso | null;
  resumen: ResumenComparacion | null;
  vista: VistaComparacion;
  filtroColumna: string | null;
  /** El informe ya se descargó: terminar no pierde nada. */
  descargado: boolean;
  configuracion: ConfiguracionEnUso | null;
  error: string | null;
}

export const estadoInicial: EstadoComparar = {
  paso: 1,
  sesion: null,
  archivos: { a: null, b: null },
  columnas: null,
  claveOriginal: null,
  claveNueva: null,
  opcionesClave: {
    recortar_espacios: true,
    ignorar_mayusculas: true,
    ignorar_acentos: false,
    ignorar_ceros_izquierda: false,
  },
  excluidas: [],
  excluidasConfiguracion: null,
  idTarea: null,
  progreso: null,
  resumen: null,
  vista: "cambios",
  filtroColumna: null,
  descargado: false,
  configuracion: null,
  error: null,
};

export type Accion =
  | { tipo: "sesion"; valor: string }
  | { tipo: "archivo"; ranura: Ranura; valor: InfoArchivo | null }
  | { tipo: "columnas"; valor: RespuestaColumnasComparacion }
  | { tipo: "clave"; ranura: Ranura; valor: string | null }
  | { tipo: "opcionClave"; clave: keyof OpcionesClave; valor: boolean }
  | { tipo: "alternarExcluida"; columna: string }
  | { tipo: "excluirTodas" }
  | { tipo: "incluirTodas" }
  | { tipo: "lanzado"; idTarea: string }
  | { tipo: "progreso"; valor: Progreso }
  | { tipo: "cancelado" }
  /** Ya no hay tarea que esperar (no existe, o se dejó de esperar): se suelta. */
  | { tipo: "tareaPerdida"; mensaje: string }
  | { tipo: "resumen"; valor: ResumenComparacion }
  | { tipo: "vista"; valor: VistaComparacion; columna?: string | null }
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

/** Cambiar los archivos, la clave, sus opciones o las columnas deja el
 *  resultado anterior sin valor: se quita, para no descargar uno de otros ajustes. */
function sinResultado(): Partial<EstadoComparar> {
  return {
    idTarea: null,
    progreso: null,
    resumen: null,
    vista: "cambios",
    filtroColumna: null,
    descargado: false,
  };
}

/** Nombres de la original que comparan (las comunes), sin las claves. */
export function comparables(estado: EstadoComparar): string[] {
  return (estado.columnas?.comunes ?? [])
    .filter((par) => par.original !== estado.claveOriginal && par.nueva !== estado.claveNueva)
    .map((par) => par.original);
}

/** Las excluidas de una configuración, cruzadas con las comunes por la forma
 *  del nombre. Las que ya no están se ignoran: no hay nada que comparar. */
function aplicarExcluidas(
  excluidas: string[],
  columnas: RespuestaColumnasComparacion,
): string[] {
  const formas = new Set(excluidas.map(formaCanonica));
  return columnas.comunes
    .filter((par) => formas.has(formaCanonica(par.original)))
    .map((par) => par.original);
}

export function reductor(estado: EstadoComparar, accion: Accion): EstadoComparar {
  switch (accion.tipo) {
    case "sesion":
      return { ...estado, sesion: accion.valor };

    case "archivo": {
      const campo = accion.ranura === "a" ? "columna_clave_original" : "columna_clave_nueva";
      return {
        ...estado,
        ...sinResultado(),
        archivos: { ...estado.archivos, [accion.ranura]: accion.valor },
        columnas: null,
        claveOriginal: accion.ranura === "a" ? null : estado.claveOriginal,
        claveNueva: accion.ranura === "b" ? null : estado.claveNueva,
        configuracion: olvidarCampo(estado.configuracion, campo),
        error: null,
      };
    }

    case "columnas": {
      // La clave puede llamarse distinto en cada versión: se comprueba contra
      // las columnas de su archivo, no contra las comunes.
      const de = (ranura: Ranura) =>
        new Set(estado.archivos[ranura]?.columnas.map((columna) => columna.nombre) ?? []);
      const enOriginal = de("a");
      const enNueva = de("b");
      // Sin nada elegido ni configuración en uso, se propone la clave que da
      // el servidor; una elegida que ya no está en su archivo se suelta.
      const proponer = !estado.configuracion;
      const claveOriginal =
        estado.claveOriginal && enOriginal.has(estado.claveOriginal)
          ? estado.claveOriginal
          : proponer
            ? accion.valor.clave_original
            : null;
      const claveNueva =
        estado.claveNueva && enNueva.has(estado.claveNueva)
          ? estado.claveNueva
          : proponer
            ? accion.valor.clave_nueva
            : null;
      const comunes = new Set(accion.valor.comunes.map((par) => par.original));
      const excluidas =
        estado.excluidasConfiguracion !== null
          ? aplicarExcluidas(estado.excluidasConfiguracion, accion.valor)
          : estado.excluidas.filter((nombre) => comunes.has(nombre));
      return { ...estado, columnas: accion.valor, claveOriginal, claveNueva, excluidas };
    }

    case "clave":
      return {
        ...estado,
        ...sinResultado(),
        // Elegir a mano cuenta como confirmar lo que se hubiera sugerido.
        configuracion: confirmar(
          estado.configuracion,
          accion.ranura === "a" ? "columna_clave_original" : "columna_clave_nueva",
        ),
        claveOriginal: accion.ranura === "a" ? accion.valor : estado.claveOriginal,
        claveNueva: accion.ranura === "b" ? accion.valor : estado.claveNueva,
      };

    case "opcionClave":
      return {
        ...estado,
        ...sinResultado(),
        opcionesClave: { ...estado.opcionesClave, [accion.clave]: accion.valor },
      };

    case "alternarExcluida":
      return {
        ...estado,
        ...sinResultado(),
        excluidas: estado.excluidas.includes(accion.columna)
          ? estado.excluidas.filter((nombre) => nombre !== accion.columna)
          : [...estado.excluidas, accion.columna],
      };

    case "excluirTodas":
      return { ...estado, ...sinResultado(), excluidas: comparables(estado) };

    case "incluirTodas":
      return { ...estado, ...sinResultado(), excluidas: [] };

    case "lanzado":
      return { ...estado, ...sinResultado(), idTarea: accion.idTarea, error: null };

    case "progreso":
      // Si el sondeo vuelve a responder, el aviso de una falla pasajera sobra.
      return {
        ...estado,
        progreso: accion.valor,
        error: accion.valor.estado === "error" ? estado.error : null,
      };

    case "cancelado":
      return { ...estado, ...sinResultado(), error: null };

    case "tareaPerdida":
      return { ...estado, ...sinResultado(), error: accion.mensaje };

    case "resumen":
      return {
        ...estado,
        resumen: accion.valor,
        error: null,
        descargado: false,
        vista: "cambios",
        filtroColumna: null,
        paso: 3,
      };

    case "vista":
      return {
        ...estado,
        vista: accion.valor,
        filtroColumna: accion.columna === undefined ? estado.filtroColumna : accion.columna,
      };

    case "descargado":
      return { ...estado, descargado: true };

    case "configuracionCargada": {
      // Del servidor y no del archivo crudo: un archivo editado a mano puede
      // omitir campos o traer valores como texto.
      const opciones = accion.opciones as {
        opciones_clave: OpcionesClave;
        columnas_excluidas: string[];
      };
      return {
        ...estado,
        ...sinResultado(),
        configuracion: accion.valor,
        opcionesClave: opciones.opciones_clave,
        excluidasConfiguracion: opciones.columnas_excluidas,
        excluidas: estado.columnas
          ? aplicarExcluidas(opciones.columnas_excluidas, estado.columnas)
          : estado.excluidas,
      };
    }

    case "configuracionResuelta": {
      if (!estado.configuracion) return estado;
      const { columnas, aplicar } = fusionarResolucion(
        estado.configuracion.columnas,
        accion.columnas,
      );
      const siguiente: EstadoComparar = {
        ...estado,
        configuracion: { ...estado.configuracion, columnas },
      };
      const original = propuesta(aplicar.find((c) => c.campo === "columna_clave_original"));
      const nueva = propuesta(aplicar.find((c) => c.campo === "columna_clave_nueva"));
      if (original !== undefined || nueva !== undefined) Object.assign(siguiente, sinResultado());
      if (original !== undefined) siguiente.claveOriginal = original;
      if (nueva !== undefined) siguiente.claveNueva = nueva;
      return siguiente;
    }

    case "confirmarSugerencia":
      return { ...estado, configuracion: confirmar(estado.configuracion, accion.clave) };

    case "quitarConfiguracion":
      return { ...estado, configuracion: null, excluidasConfiguracion: null };

    case "paso":
      return { ...estado, paso: accion.valor, error: null };

    case "error":
      return { ...estado, error: accion.valor };
  }
}

/** La comparación está lanzada y todavía no terminó. Mientras tanto no se
 *  puede lanzar otra ni salir del paso, aunque el sondeo esté fallando: la
 *  tarea sigue en el servidor. Se suelta al terminar, al cancelarla o al perderla. */
export function enMarcha(estado: EstadoComparar): boolean {
  return Boolean(estado.idTarea) && !estado.resumen && estado.progreso?.estado !== "error";
}

/** Indica si se puede avanzar desde el paso indicado. */
export function puedeAvanzar(estado: EstadoComparar, paso: Paso): boolean {
  switch (paso) {
    case 1:
      return Boolean(estado.archivos.a && estado.archivos.b);
    case 2:
      return Boolean(estado.resumen);
    case 3:
      return false;
  }
}

/** Se puede dar clic en «Comparar»: las dos claves, alguna columna y nada por confirmar. */
export function puedeComparar(estado: EstadoComparar): boolean {
  const marcadas = comparables(estado).filter((nombre) => !estado.excluidas.includes(nombre));
  return (
    Boolean(estado.claveOriginal && estado.claveNueva) &&
    marcadas.length > 0 &&
    porConfirmar(estado.configuracion, CAMPOS_COMPARAR).length === 0
  );
}

function confirmar(
  configuracion: ConfiguracionEnUso | null,
  clave: string,
): ConfiguracionEnUso | null {
  if (!configuracion || configuracion.confirmadas.includes(clave)) return configuracion;
  return { ...configuracion, confirmadas: [...configuracion.confirmadas, clave] };
}

/** Un archivo nuevo en un lado deja otra vez pendiente su clave, para que la
 *  configuración se le aplique a él, sin darla por confirmada. */
function olvidarCampo(
  configuracion: ConfiguracionEnUso | null,
  campo: string,
): ConfiguracionEnUso | null {
  if (!configuracion) return configuracion;
  return {
    ...configuracion,
    columnas: configuracion.columnas.map((c) =>
      c.campo === campo ? { ...c, estado: "pendiente", columna: null, parecido: null } : c,
    ),
    confirmadas: configuracion.confirmadas.filter((clave) => clave !== campo),
  };
}
