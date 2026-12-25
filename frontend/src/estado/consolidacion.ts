/** Estado del asistente de consolidación del archivo base. */

import type { InfoArchivo } from "../tipos/api";
import type {
  EntradaBitacora,
  EstadoConsolidacion,
  OpcionesClave,
  Pareja,
  ResultadoAplicacion,
  ResumenInforme,
} from "../tipos/consolidacion";
import { fusionarResolucion, propuesta } from "../servicios/configuracion";
import type { ColumnaResuelta, ConfiguracionEnUso } from "../tipos/configuracion";

export type PasoConsolidacion = 1 | 2 | 3 | 4;

export const PASOS_CONSOLIDACION: { numero: PasoConsolidacion; titulo: string }[] = [
  { numero: 1, titulo: "Archivo base" },
  { numero: 2, titulo: "Archivos devueltos" },
  { numero: 3, titulo: "Columnas" },
  { numero: 4, titulo: "Revisar y aplicar" },
];

export interface EstadoConsolidar {
  paso: PasoConsolidacion;
  base: InfoArchivo | null;
  aportaciones: InfoArchivo[];
  claveBase: string | null;
  claveAportacion: string | null;
  parejas: Pareja[];
  opcionesClave: OpcionesClave;
  permitirBorrado: boolean;
  /** Si hay clave repetida en el base, escribir el dato devuelto en todas las
   *  filas que la comparten, en vez de dejarlas fuera. */
  aplicarClaveRepetidaBase: boolean;
  resumen: ResumenInforme | null;
  /** Se guardan las exclusiones, no las inclusiones: el caso normal es
   *  "aplícalo todo menos estos", y así no se arrastran miles de marcas. */
  exclusiones: Set<string>;
  /** identificador del cambio -> archivo que gana el conflicto. */
  conflictos: Record<string, string>;
  version: number;
  bitacora: EntradaBitacora[];
  /** Resultado de la última aplicación, para mostrarlo y ofrecer la descarga. */
  ultimaAplicacion: ResultadoAplicacion | null;
  /** Las decisiones con las que se aplicó, para recuperarlas si se deshace. */
  decisionesAplicadas: { exclusiones: Set<string>; conflictos: Record<string, string> } | null;
  /** Versión del base que ya se descargó; si es distinta de `version`, hay
   *  trabajo que se perdería al terminar. */
  versionDescargada: number | null;
  /** La configuración guardada que se está usando, si hay una. */
  configuracion: ConfiguracionEnUso | null;
  error: string | null;
  /** Devueltos que no se pudieron cargar: nombre del archivo -> por qué. Aparte
   *  de `error` para que otra subida que sí termina no los borre. */
  fallasCarga: Record<string, string>;
}

export const estadoInicialConsolidar: EstadoConsolidar = {
  paso: 1,
  base: null,
  aportaciones: [],
  claveBase: null,
  claveAportacion: null,
  parejas: [],
  opcionesClave: {
    recortar_espacios: true,
    ignorar_mayusculas: true,
    ignorar_acentos: false,
    ignorar_ceros_izquierda: false,
  },
  permitirBorrado: false,
  aplicarClaveRepetidaBase: false,
  resumen: null,
  exclusiones: new Set(),
  conflictos: {},
  version: 0,
  bitacora: [],
  ultimaAplicacion: null,
  decisionesAplicadas: null,
  versionDescargada: null,
  configuracion: null,
  error: null,
  fallasCarga: {},
};

export type AccionConsolidar =
  | { tipo: "base"; valor: InfoArchivo | null }
  | { tipo: "aportaciones"; valor: InfoArchivo[] }
  | { tipo: "claveBase"; valor: string | null }
  | { tipo: "claveAportacion"; valor: string | null }
  | { tipo: "parejas"; valor: Pareja[] }
  | { tipo: "opcionClave"; clave: keyof OpcionesClave; valor: boolean }
  | { tipo: "permitirBorrado"; valor: boolean }
  | { tipo: "aplicarClaveRepetidaBase"; valor: boolean }
  | { tipo: "resumen"; valor: ResumenInforme | null; conservarDecisiones?: boolean }
  | { tipo: "alternarExclusion"; identificador: string }
  | { tipo: "excluirVarios"; identificadores: string[]; excluir: boolean }
  | { tipo: "resolverConflicto"; identificador: string; origen: string }
  | {
      tipo: "aplicado";
      resultado: ResultadoAplicacion;
      bitacora: EntradaBitacora[];
      base: InfoArchivo | null;
    }
  | { tipo: "deshecho"; estado: EstadoConsolidacion }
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
  | { tipo: "siguienteTanda" }
  | { tipo: "paso"; valor: PasoConsolidacion }
  | { tipo: "error"; valor: string | null }
  /** Con `mensaje` nulo, se quita el aviso de ese archivo. */
  | { tipo: "fallaCarga"; archivo: string; mensaje: string | null }
  | { tipo: "reiniciar" };

/** Cambiar los datos de entrada invalida cualquier informe ya calculado. */
function sinInforme(): Partial<EstadoConsolidar> {
  return { resumen: null, exclusiones: new Set(), conflictos: {}, error: null };
}

export function reductorConsolidar(
  estado: EstadoConsolidar,
  accion: AccionConsolidar,
): EstadoConsolidar {
  switch (accion.tipo) {
    case "base":
      // Cambiar de base deja sin sentido las columnas y lo devuelto.
      return {
        ...estado,
        ...sinInforme(),
        base: accion.valor,
        // Otro base: lo que la configuración encontró en el anterior ya no
        // vale; esos campos vuelven a esperar a este.
        configuracion: olvidarBase(estado.configuracion),
        aportaciones: [],
        claveBase: null,
        claveAportacion: null,
        parejas: [],
        version: 0,
        bitacora: [],
        fallasCarga: {},
      };

    case "aportaciones":
      return { ...estado, ...sinInforme(), aportaciones: accion.valor };

    case "claveBase":
      return {
        ...estado,
        ...sinInforme(),
        configuracion: confirmar(estado.configuracion, "columna_clave_base"),
        claveBase: accion.valor,
      };

    case "claveAportacion":
      return {
        ...estado,
        ...sinInforme(),
        configuracion: confirmar(estado.configuracion, "columna_clave_aportacion"),
        claveAportacion: accion.valor,
      };

    case "configuracionCargada": {
      // Del servidor y no del archivo crudo (ver el reductor del cruce).
      const opciones = accion.opciones as {
        opciones_clave: OpcionesClave;
        permitir_borrado: boolean;
        aplicar_a_clave_repetida_base: boolean;
      };
      return {
        ...estado,
        ...sinInforme(),
        configuracion: accion.valor,
        opcionesClave: opciones.opciones_clave,
        permitirBorrado: opciones.permitir_borrado,
        aplicarClaveRepetidaBase: opciones.aplicar_a_clave_repetida_base,
      };
    }

    case "configuracionResuelta": {
      if (!estado.configuracion) return estado;
      const { columnas, aplicar } = fusionarResolucion(
        estado.configuracion.columnas,
        accion.columnas,
      );
      const siguiente: EstadoConsolidar = {
        ...estado,
        configuracion: { ...estado.configuracion, columnas },
      };
      const clave = (campo: string) =>
        propuesta(aplicar.find((c) => c.campo === campo && c.indice === null));
      const claveBase = clave("columna_clave_base");
      const claveAportacion = clave("columna_clave_aportacion");
      if (claveBase !== undefined) siguiente.claveBase = claveBase;
      if (claveAportacion !== undefined) siguiente.claveAportacion = claveAportacion;
      // Las parejas se rehacen enteras si llegó algo nuevo de alguna: una
      // pareja con el destino en el base y el origen sin encontrar entra con
      // el origen vacío, para que la persona lo elija.
      if (aplicar.some((c) => c.campo.startsWith("parejas."))) {
        const parejas: Pareja[] = [];
        const fuera: string[] = [];
        for (const destino of columnas.filter((c) => c.campo === "parejas.destino")) {
          const nombre = propuesta(destino);
          // Una pareja sin destino en el base, o con el mismo destino que otra,
          // no entra en la lista: lo suyo queda decidido (no hay nada que
          // confirmar en pantalla) y se avisa aparte.
          if (nombre === undefined || parejas.some((p) => p.destino === nombre)) {
            fuera.push(`parejas.destino:${destino.indice}`, `parejas.origen:${destino.indice}`);
            continue;
          }
          const origen = columnas.find(
            (c) => c.campo === "parejas.origen" && c.indice === destino.indice,
          );
          parejas.push({ destino: nombre, origen: propuesta(origen) ?? "" });
        }
        siguiente.parejas = parejas;
        if (siguiente.configuracion) {
          siguiente.configuracion = {
            ...siguiente.configuracion,
            confirmadas: [...new Set([...siguiente.configuracion.confirmadas, ...fuera])],
          };
        }
      }
      return { ...siguiente, ...sinInforme() };
    }

    case "confirmarSugerencia":
      return { ...estado, configuracion: confirmar(estado.configuracion, accion.clave) };

    case "quitarConfiguracion":
      return { ...estado, configuracion: null };

    case "parejas":
      return { ...estado, ...sinInforme(), parejas: accion.valor };

    case "opcionClave":
      return {
        ...estado,
        ...sinInforme(),
        opcionesClave: { ...estado.opcionesClave, [accion.clave]: accion.valor },
      };

    case "permitirBorrado":
      return { ...estado, ...sinInforme(), permitirBorrado: accion.valor };

    case "aplicarClaveRepetidaBase":
      return { ...estado, ...sinInforme(), aplicarClaveRepetidaBase: accion.valor };

    case "resumen":
      // Tras deshacer se recalcula el mismo informe: los identificadores son
      // «fila|columna», así que las decisiones de antes siguen valiendo y
      // tirarlas obligaría a repetir el trabajo.
      return {
        ...estado,
        resumen: accion.valor,
        // Lo que ya se decidió en una ronda anterior parte desmarcado: un
        // devuelto nuevo no pasa por encima de una decisión sin que se note.
        exclusiones: accion.conservarDecisiones
          ? estado.exclusiones
          : new Set(accion.valor?.ya_decididos ?? []),
        conflictos: accion.conservarDecisiones ? estado.conflictos : {},
        paso: accion.valor ? 4 : estado.paso,
        error: null,
      };

    case "alternarExclusion": {
      const exclusiones = new Set(estado.exclusiones);
      if (exclusiones.has(accion.identificador)) {
        exclusiones.delete(accion.identificador);
      } else {
        exclusiones.add(accion.identificador);
      }
      return { ...estado, exclusiones };
    }

    case "excluirVarios": {
      const exclusiones = new Set(estado.exclusiones);
      for (const identificador of accion.identificadores) {
        if (accion.excluir) {
          exclusiones.add(identificador);
        } else {
          exclusiones.delete(identificador);
        }
      }
      return { ...estado, exclusiones };
    }

    case "resolverConflicto": {
      // Elegir un valor es pedir que se aplique: si la celda estaba desmarcada
      // (a mano o por una decisión anterior), deja de estarlo.
      const exclusiones = new Set(estado.exclusiones);
      exclusiones.delete(accion.identificador);
      return {
        ...estado,
        exclusiones,
        conflictos: { ...estado.conflictos, [accion.identificador]: accion.origen },
      };
    }

    case "fallaCarga": {
      const fallasCarga = { ...estado.fallasCarga };
      if (accion.mensaje === null) delete fallasCarga[accion.archivo];
      else fallasCarga[accion.archivo] = accion.mensaje;
      return { ...estado, fallasCarga };
    }

    case "aplicado":
      // La base queda actualizada y el informe deja de valer, pero se sigue en
      // el paso 4 para poder descargar antes de pasar a la siguiente tanda.
      // Las celdas cambiaron, así que se refresca también la descripción de
      // columnas: si no, «separar por columna» seguiría viendo las cifras de
      // antes de aplicar (vacíos, valores distintos) en vez de las actuales.
      return {
        ...estado,
        base: accion.base ?? estado.base,
        // El servidor ya apartó los devueltos de esta ronda: si la interfaz los
        // siguiera listando, «Calcular» fallaría con archivos que parecen estar.
        aportaciones: [],
        version: accion.resultado.version,
        bitacora: accion.bitacora,
        ultimaAplicacion: accion.resultado,
        decisionesAplicadas: { exclusiones: estado.exclusiones, conflictos: estado.conflictos },
        resumen: null,
        exclusiones: new Set(),
        conflictos: {},
        error: null,
      };

    case "deshecho":
      // El servidor devuelve el base y los archivos devueltos de antes de
      // aplicar; la configuración de columnas sigue valiendo, así que basta
      // con recalcular el informe.
      return {
        ...estado,
        resumen: null,
        error: null,
        base: accion.estado.base,
        aportaciones: accion.estado.aportaciones,
        version: accion.estado.version,
        bitacora: accion.estado.bitacora,
        ultimaAplicacion: null,
        exclusiones: estado.decisionesAplicadas?.exclusiones ?? new Set(),
        conflictos: estado.decisionesAplicadas?.conflictos ?? {},
        decisionesAplicadas: null,
      };

    case "descargado":
      return { ...estado, versionDescargada: estado.version };

    case "siguienteTanda":
      return {
        ...estado,
        aportaciones: [],
        ultimaAplicacion: null,
        resumen: null,
        exclusiones: new Set(),
        conflictos: {},
        paso: 2,
        error: null,
        fallasCarga: {},
      };

    case "paso":
      return { ...estado, paso: accion.valor, error: null };

    case "error":
      return { ...estado, error: accion.valor };

    case "reiniciar":
      return { ...estadoInicialConsolidar, exclusiones: new Set() };
  }
}

export function puedeAvanzarConsolidar(
  estado: EstadoConsolidar,
  paso: PasoConsolidacion,
): boolean {
  switch (paso) {
    case 1:
      return Boolean(estado.base);
    case 2:
      return estado.aportaciones.length > 0;
    case 3:
      // Una columna marcada sin origen se quedaría fuera sin avisar.
      return Boolean(
        estado.claveBase &&
          estado.claveAportacion &&
          estado.parejas.length > 0 &&
          estado.parejas.every((pareja) => pareja.destino && pareja.origen),
      );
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

/** Cambiar el base vacía también los devueltos: todo vuelve a «pendiente» y
 *  se olvidan las confirmaciones, para que una sugerencia sobre los archivos
 *  nuevos no cuente como ya confirmada. */
function olvidarBase(configuracion: ConfiguracionEnUso | null): ConfiguracionEnUso | null {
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

/** Campos de consolidar que hay que confirmar si llegan sugeridos. */
export const CAMPOS_CONSOLIDAR = [
  "columna_clave_base",
  "columna_clave_aportacion",
  "parejas.destino",
  "parejas.origen",
];
