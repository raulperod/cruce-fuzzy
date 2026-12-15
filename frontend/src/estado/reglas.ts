/** Estado del asistente «Poner reglas de captura» y su reductor.
 *
 *  La contraseña de la hoja NO está aquí: vive sólo en el estado del componente
 *  del último paso, para que nunca llegue a `sessionStorage`. Tampoco hay una
 *  tarea en marcha en este estado: la copia se genera con `useGeneracion`, que
 *  vive en el componente, así que "en marcha" lo sabe el asistente. */

import {
  claveCampo,
  fusionarResolucion,
  hoy,
  porConfirmar,
  propuesta,
} from "../servicios/configuracion";
import type { InfoArchivo } from "../tipos/api";
import type {
  ArchivoConfiguracion,
  ColumnaResuelta,
  ConfiguracionEnUso,
  ConfiguracionReglas,
} from "../tipos/configuracion";
import type { Regla, RespuestaColumnasReglas, RespuestaRevisarReglas } from "../tipos/reglas";

export type Paso = 1 | 2 | 3;

export const PASOS: { numero: Paso; titulo: string }[] = [
  { numero: 1, titulo: "Cargar archivo" },
  { numero: 2, titulo: "Reglas" },
  { numero: 3, titulo: "Resultado" },
];

/** El campo de la configuración que hay que confirmar si llega sugerido. */
export const CAMPO_COLUMNAS_REGLAS = "reglas.columnas";
export const CAMPOS_REGLAS = [CAMPO_COLUMNAS_REGLAS];

/** Una regla o columna de captura de la configuración que no se aplicó, y por qué. */
export interface Descartada {
  guardada: string;
  motivo: string;
}

export interface EstadoReglas {
  paso: Paso;
  sesion: string | null;
  archivo: InfoArchivo | null;
  /** Las columnas del archivo; nulo hasta que responde el servidor. */
  columnas: string[] | null;
  /** Un .csv o .xls: sale como .xlsx de datos. */
  saleSinFormato: boolean;
  reglas: Regla[];
  columnasCaptura: string[];
  /** La casilla de proteger la hoja. La contraseña, no: véase arriba. */
  proteger: boolean;
  /** Lo que respondió el servidor al revisar las reglas de `revisionDe`. */
  revision: RespuestaRevisarReglas | null;
  /** La petición (`firmaReglas`) a la que corresponde `revision`. */
  revisionDe: string | null;
  /** El error de las reglas de `revisionDe` (el mensaje ya dice la columna). */
  errorRevision: string | null;
  /** No se pudo revisar (red, servidor, entrada caducada): no es un error de
   *  las reglas, no cuenta como revisado y no se guarda al recargar. */
  falloRevision: string | null;
  /** El archivo con las reglas ya se descargó: terminar no pierde nada. */
  descargado: boolean;
  configuracion: ConfiguracionEnUso | null;
  descartadas: Descartada[];
  error: string | null;
}

export const estadoInicial: EstadoReglas = {
  paso: 1,
  sesion: null,
  archivo: null,
  columnas: null,
  saleSinFormato: false,
  reglas: [],
  columnasCaptura: [],
  proteger: false,
  revision: null,
  revisionDe: null,
  errorRevision: null,
  falloRevision: null,
  descargado: false,
  configuracion: null,
  descartadas: [],
  error: null,
};

export type Accion =
  | { tipo: "sesion"; valor: string }
  | { tipo: "archivo"; valor: InfoArchivo | null }
  | { tipo: "columnas"; valor: RespuestaColumnasReglas }
  | { tipo: "reglas"; reglas: Regla[]; columnasCaptura: string[] }
  | { tipo: "proteger"; valor: boolean }
  | { tipo: "revision"; firma: string; valor: RespuestaRevisarReglas | null; error: string | null }
  | { tipo: "falloRevision"; firma: string; mensaje: string | null }
  | { tipo: "descargado" }
  | { tipo: "configuracionCargada"; valor: ConfiguracionEnUso }
  | { tipo: "configuracionResuelta"; columnas: ColumnaResuelta[] }
  | { tipo: "confirmarSugerencia"; clave: string }
  | { tipo: "descartarSugerencia"; clave: string }
  | { tipo: "quitarConfiguracion" }
  | { tipo: "paso"; valor: Paso }
  | { tipo: "error"; valor: string | null };

/** Identifica el archivo y las reglas: una revisión sólo vale para la petición
 *  exacta con la que se pidió. La casilla de proteger no cuenta: revisar nunca
 *  lleva contraseña. */
export function firmaReglas(estado: EstadoReglas): string {
  const archivo = estado.archivo
    ? [estado.archivo.nombre_mostrado, estado.archivo.hoja_activa, estado.archivo.filas]
    : null;
  return JSON.stringify([archivo, estado.reglas, estado.columnasCaptura]);
}

/** La revisión corresponde a las reglas que hay ahora. */
export function revisionVigente(estado: EstadoReglas): boolean {
  return Boolean(estado.revision) && estado.revisionDe === firmaReglas(estado);
}

/** Las columnas de la configuración, en el orden en que el servidor las numera
 *  (`ConfiguracionReglas.columnas_nombradas`): las de cada regla y las de sus
 *  condiciones, y después las de captura; sin repetir. */
export function columnasNombradas(reglas: Regla[], columnasCaptura: string[]): string[] {
  const vistas = new Set<string>();
  for (const regla of reglas) {
    vistas.add(regla.columna);
    if (regla.clase === "dependencia") {
      for (const condicion of regla.condiciones) vistas.add(condicion.columna);
    }
  }
  for (const columna of columnasCaptura) vistas.add(columna);
  return [...vistas];
}

/** El archivo de configuración con las reglas de ahora: nunca la contraseña. */
export function construirConfiguracion(
  estado: EstadoReglas,
  nombre: string,
): ArchivoConfiguracion {
  const reglas: ConfiguracionReglas = {
    reglas: estado.reglas,
    columnas_captura: estado.columnasCaptura,
    proteger: estado.proteger,
  };
  return {
    formato: "crucefuzzy-configuracion",
    version: 1,
    tarea: "reglas",
    nombre,
    guardada: hoy(),
    reglas,
  };
}

/** Cualquier cambio de las reglas deja el archivo anterior sin descargar. */
function sinDescarga(): Partial<EstadoReglas> {
  return { descargado: false };
}

/** Cambiar el archivo (o la hoja) deja las reglas de antes sin sentido. */
function sinReglas(): Partial<EstadoReglas> {
  return {
    reglas: [],
    columnasCaptura: [],
    revision: null,
    revisionDe: null,
    errorRevision: null,
    falloRevision: null,
    descargado: false,
    descartadas: [],
  };
}

export function reductor(estado: EstadoReglas, accion: Accion): EstadoReglas {
  switch (accion.tipo) {
    case "sesion":
      return { ...estado, sesion: accion.valor };

    case "archivo":
      return {
        ...estado,
        ...sinReglas(),
        archivo: accion.valor,
        columnas: null,
        saleSinFormato: false,
        configuracion: olvidarArchivo(estado.configuracion),
        error: null,
      };

    case "columnas":
      return {
        ...estado,
        columnas: accion.valor.columnas,
        saleSinFormato: accion.valor.sale_sin_formato,
      };

    case "reglas":
      return {
        ...estado,
        ...sinDescarga(),
        reglas: accion.reglas,
        columnasCaptura: accion.columnasCaptura,
        falloRevision: null,
        error: null,
      };

    case "proteger":
      return { ...estado, ...sinDescarga(), proteger: accion.valor };

    case "revision":
      // Una respuesta de una petición anterior no vale: se descarta aquí, con
      // el estado actual, y no con el que vio quien la pidió.
      if (accion.firma !== firmaReglas(estado)) return estado;
      return {
        ...estado,
        revision: accion.valor,
        revisionDe: accion.firma,
        errorRevision: accion.error,
        falloRevision: null,
      };

    case "falloRevision":
      // Sólo vale para las reglas que se estaban revisando; `mensaje: null` lo
      // quita («Volver a intentarlo»).
      if (accion.mensaje !== null && accion.firma !== firmaReglas(estado)) return estado;
      return { ...estado, falloRevision: accion.mensaje };

    case "descargado":
      return { ...estado, descargado: true };

    case "configuracionCargada":
      return {
        ...estado,
        // Todo pendiente: se empareja cuando se sepa qué columnas tiene el
        // archivo (véase el asistente), también si ya estaba.
        configuracion: olvidarArchivo(accion.valor),
        descartadas: [],
      };

    case "configuracionResuelta":
      return aplicarResolucion(estado, accion.columnas);

    case "confirmarSugerencia":
      return { ...estado, configuracion: confirmar(estado.configuracion, accion.clave) };

    case "descartarSugerencia":
      return descartarSugerencia(estado, accion.clave);

    case "quitarConfiguracion":
      return { ...estado, configuracion: null, descartadas: [] };

    case "paso":
      return { ...estado, paso: accion.valor, error: null };

    case "error":
      return { ...estado, error: accion.valor };
  }
}

/** Aplica lo que el servidor emparejó a todas las reglas de la configuración.
 *  El servidor numera las columnas de la configuración (`columnasNombradas`) y
 *  empareja cada una una sola vez; aquí se pone el nombre emparejado en cada
 *  regla, condición y columna de captura que la usa.
 *
 *  Una regla que usa una columna que no está en este archivo no se aplica
 *  (escribirla sobre otra columna sería adivinar): queda en `descartadas`. */
function aplicarResolucion(estado: EstadoReglas, nuevas: ColumnaResuelta[]): EstadoReglas {
  const guardada = estado.configuracion?.archivo.reglas;
  // Sin las columnas del archivo no se puede decidir: el asistente vuelve a
  // pedir la resolución cuando llegan.
  if (!estado.configuracion || !guardada || !estado.columnas) return estado;
  const { columnas, aplicar } = fusionarResolucion(estado.configuracion.columnas, nuevas);
  const siguiente: EstadoReglas = {
    ...estado,
    configuracion: { ...estado.configuracion, columnas },
  };
  if (aplicar.length === 0) return siguiente;

  const aplicada = reglasDeConfiguracion(guardada, columnas, estado.columnas);

  return {
    ...siguiente,
    ...sinDescarga(),
    reglas: aplicada.reglas,
    columnasCaptura: aplicada.columnasCaptura,
    proteger: guardada.proteger,
    revision: null,
    revisionDe: null,
    errorRevision: null,
    falloRevision: null,
    descartadas: aplicada.descartadas,
  };
}

/** Pone las columnas de este archivo en las reglas guardadas. `columnasResueltas`
 *  es lo que el servidor emparejó (campo `reglas.columnas`, numerado según
 *  `columnasNombradas`) y `columnasArchivo`, las del archivo en su orden.
 *
 *  Una regla que usa una columna que no está en este archivo no se aplica
 *  (escribirla sobre otra columna sería adivinar): queda en `descartadas`. */
export function reglasDeConfiguracion(
  guardada: ConfiguracionReglas,
  columnasResueltas: ColumnaResuelta[],
  columnasArchivo: string[],
): { reglas: Regla[]; columnasCaptura: string[]; descartadas: Descartada[] } {
  const nombres = columnasNombradas(guardada.reglas, guardada.columnas_captura);
  const nuevoNombre = new Map<string, string | undefined>();
  nombres.forEach((nombre, indice) => {
    const campo = columnasResueltas.find((c) => c.campo === CAMPO_COLUMNAS_REGLAS && c.indice === indice);
    nuevoNombre.set(nombre, propuesta(campo));
  });

  const descartadas: Descartada[] = [];
  const reglas: Regla[] = [];
  for (const regla of guardada.reglas) {
    const usadas =
      regla.clase === "dependencia"
        ? [regla.columna, ...regla.condiciones.map((c) => c.columna)]
        : [regla.columna];
    const falta = usadas.find((columna) => !nuevoNombre.get(columna));
    if (falta !== undefined) {
      descartadas.push({
        guardada: regla.columna,
        motivo: `la columna «${falta}» no está en este archivo`,
      });
      continue;
    }
    reglas.push(
      regla.clase === "dependencia"
        ? {
            ...regla,
            columna: nuevoNombre.get(regla.columna)!,
            condiciones: regla.condiciones.map((c) => ({
              ...c,
              columna: nuevoNombre.get(c.columna)!,
            })),
          }
        : { ...regla, columna: nuevoNombre.get(regla.columna)! },
    );
  }
  const captura: string[] = [];
  for (const columna of guardada.columnas_captura) {
    const nueva = nuevoNombre.get(columna);
    if (nueva) {
      if (!captura.includes(nueva)) captura.push(nueva);
    } else {
      descartadas.push({ guardada: columna, motivo: "no está en este archivo (columna de captura)" });
    }
  }

  return {
    reglas,
    // En el orden del archivo, como las ordena el editor al marcarlas.
    columnasCaptura: columnasArchivo.filter((c) => captura.includes(c)),
    descartadas,
  };
}

/** «No es esa columna»: se quitan las reglas que usan la sugerida y se da por
 *  decidida (si no, «Continuar» quedaría bloqueado para siempre). */
function descartarSugerencia(estado: EstadoReglas, clave: string): EstadoReglas {
  const sugerida = estado.configuracion?.columnas.find(
    (c) => claveCampo(c.campo, c.indice) === clave,
  );
  const nombre = sugerida?.columna;
  const guardada = sugerida?.guardada;
  const configuracion = confirmar(estado.configuracion, clave);
  if (!nombre) return { ...estado, configuracion };
  const usa = (regla: Regla) =>
    regla.columna === nombre ||
    (regla.clase === "dependencia" && regla.condiciones.some((c) => c.columna === nombre));
  const quitadas = estado.reglas.filter(usa);
  return {
    ...estado,
    ...sinDescarga(),
    configuracion,
    reglas: estado.reglas.filter((regla) => !usa(regla)),
    columnasCaptura: estado.columnasCaptura.filter((c) => c !== nombre),
    descartadas: [
      ...estado.descartadas,
      {
        guardada: guardada ?? nombre,
        motivo:
          quitadas.length > 0
            ? "se quitaron sus reglas porque la columna sugerida no era la misma"
            : "se quitó porque la columna sugerida no era la misma",
      },
    ],
  };
}

/** Indica si se puede avanzar desde el paso indicado. */
export function puedeAvanzar(estado: EstadoReglas, paso: Paso): boolean {
  switch (paso) {
    case 1:
      return Boolean(estado.archivo && estado.columnas && estado.columnas.length > 0);
    case 2:
      return (
        estado.reglas.length > 0 &&
        porConfirmar(estado.configuracion, CAMPOS_REGLAS).length === 0 &&
        revisionVigente(estado) &&
        !estado.errorRevision
      );
    case 3:
      return false;
  }
}

/** Hay un archivo con reglas que se perdería sin haberlo descargado. */
export function trabajoSinDescargar(estado: EstadoReglas): boolean {
  return estado.paso === 3 && estado.reglas.length > 0 && !estado.descargado;
}

/** Lo que dice la confirmación antes de tirar las reglas escritas. */
export const AVISO_DESCARTAR_REGLAS =
  "Se descartarán las reglas que ya escribió para este archivo. Si las va a repetir con otro, guárdelas antes como configuración.";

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
