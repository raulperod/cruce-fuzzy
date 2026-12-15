/** Estado del asistente «Unir varios archivos» y su reductor. */

import type { InfoArchivo, Progreso } from "../tipos/api";
import type { FormatoUnion, RespuestaPlanUnion, ResumenUnion } from "../tipos/union";

export type Paso = 1 | 2 | 3;

export const PASOS: { numero: Paso; titulo: string }[] = [
  { numero: 1, titulo: "Archivos" },
  { numero: 2, titulo: "Columnas" },
  { numero: 3, titulo: "Resultado" },
];

export interface EstadoUnir {
  paso: Paso;
  sesion: string | null;
  /** En el orden en que se unirán: el primero manda. */
  archivos: InfoArchivo[];
  plan: RespuestaPlanUnion | null;
  /** Agregar la columna ARCHIVO con el nombre de cada uno. */
  conOrigen: boolean;
  idTarea: string | null;
  progreso: Progreso | null;
  resumen: ResumenUnion | null;
  formato: FormatoUnion;
  /** El archivo unido ya se descargó: terminar no pierde nada. */
  descargado: boolean;
  error: string | null;
}

export const estadoInicial: EstadoUnir = {
  paso: 1,
  sesion: null,
  archivos: [],
  plan: null,
  conOrigen: true,
  idTarea: null,
  progreso: null,
  resumen: null,
  formato: "formato",
  descargado: false,
  error: null,
};

export type Accion =
  | { tipo: "sesion"; valor: string }
  | { tipo: "archivoAnadido"; valor: InfoArchivo }
  | { tipo: "archivoCambiado"; valor: InfoArchivo }
  | { tipo: "archivoQuitado"; ranura: string }
  | { tipo: "mover"; ranura: string; direccion: -1 | 1 }
  | { tipo: "plan"; valor: RespuestaPlanUnion }
  | { tipo: "conOrigen"; valor: boolean }
  | { tipo: "lanzado"; idTarea: string }
  | { tipo: "progreso"; valor: Progreso }
  | { tipo: "cancelado" }
  /** Ya no hay tarea que esperar (no existe, o se dejó de esperar): se suelta. */
  | { tipo: "tareaPerdida"; mensaje: string }
  | { tipo: "resumen"; valor: ResumenUnion }
  | { tipo: "formato"; valor: FormatoUnion }
  | { tipo: "descargado" }
  | { tipo: "paso"; valor: Paso }
  | { tipo: "error"; valor: string | null };

/** Cualquier cambio de archivos, de su orden o de la columna de origen deja
 *  el plan y el resultado anteriores sin valor. */
function sinResultado(): Partial<EstadoUnir> {
  return { plan: null, idTarea: null, progreso: null, resumen: null, descargado: false };
}

export function reductor(estado: EstadoUnir, accion: Accion): EstadoUnir {
  switch (accion.tipo) {
    case "sesion":
      return { ...estado, sesion: accion.valor };

    case "archivoAnadido":
      return {
        ...estado,
        ...sinResultado(),
        archivos: [...estado.archivos, accion.valor],
        error: null,
      };

    case "archivoCambiado":
      return {
        ...estado,
        ...sinResultado(),
        archivos: estado.archivos.map((info) =>
          info.ranura === accion.valor.ranura ? accion.valor : info,
        ),
      };

    case "archivoQuitado":
      return {
        ...estado,
        ...sinResultado(),
        archivos: estado.archivos.filter((info) => info.ranura !== accion.ranura),
      };

    case "mover": {
      const desde = estado.archivos.findIndex((info) => info.ranura === accion.ranura);
      const hasta = desde + accion.direccion;
      if (desde < 0 || hasta < 0 || hasta >= estado.archivos.length) return estado;
      const archivos = [...estado.archivos];
      [archivos[desde], archivos[hasta]] = [archivos[hasta], archivos[desde]];
      return { ...estado, ...sinResultado(), archivos };
    }

    case "plan":
      return { ...estado, plan: accion.valor };

    case "conOrigen":
      return { ...estado, ...sinResultado(), plan: estado.plan, conOrigen: accion.valor };

    case "lanzado":
      return {
        ...estado,
        idTarea: accion.idTarea,
        progreso: null,
        resumen: null,
        descargado: false,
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
      return { ...estado, idTarea: null, progreso: null, resumen: null, error: null };

    case "tareaPerdida":
      return { ...estado, idTarea: null, progreso: null, resumen: null, error: accion.mensaje };

    case "resumen":
      return {
        ...estado,
        resumen: accion.valor,
        // Con el primero en Excel, lo natural es conservar su formato.
        formato: accion.valor.admite_formato ? "formato" : "xlsx",
        descargado: false,
        error: null,
        paso: 3,
      };

    case "formato":
      return { ...estado, formato: accion.valor };

    case "descargado":
      return { ...estado, descargado: true };

    case "paso":
      return { ...estado, paso: accion.valor, error: null };

    case "error":
      return { ...estado, error: accion.valor };
  }
}

/** La unión está lanzada y todavía no terminó. Mientras tanto no se puede
 *  lanzar otra ni salir del paso, aunque el sondeo esté fallando: la tarea
 *  sigue en el servidor. Se suelta al terminar, al cancelarla o al perderla. */
export function enMarcha(estado: EstadoUnir): boolean {
  return Boolean(estado.idTarea) && !estado.resumen && estado.progreso?.estado !== "error";
}

/** Indica si se puede avanzar desde el paso indicado. */
export function puedeAvanzar(estado: EstadoUnir, paso: Paso): boolean {
  switch (paso) {
    case 1:
      return estado.archivos.length >= 2;
    case 2:
      return Boolean(estado.resumen);
    case 3:
      return false;
  }
}
