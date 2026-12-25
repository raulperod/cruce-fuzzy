/** Estado del asistente de cuatro pasos y su reductor. */

import type {
  Algoritmo,
  ClaveLimpieza,
  Equivalencia,
  Decision,
  Importancia,
  InfoArchivo,
  OpcionesNormalizacion,
  PerfilColumna,
  Progreso,
  Ranura,
  ResumenCruce,
} from "../tipos/api";
import type { ColumnaResuelta, ConfiguracionEnUso } from "../tipos/configuracion";
import {
  claveCampo,
  exactasSinDecidir,
  fusionarResolucion,
  porConfirmar,
  propuesta,
} from "../servicios/configuracion";
import { MAX_OTROS_DATOS, faltanColumnas } from "../servicios/datosCruce";

export type Paso = 1 | 2 | 3 | 4;

export const PASOS: { numero: Paso; titulo: string }[] = [
  { numero: 1, titulo: "Cargar archivos" },
  { numero: 2, titulo: "Columnas a comparar" },
  { numero: 3, titulo: "Similitud" },
  { numero: 4, titulo: "Resultado" },
];

/** Una columna puesta en un selector; vacía, si falta elegirla. */
export interface ColumnaElegida {
  columna: string;
  /** La clave (`claveCampo`) de la configuración de la que salió. Va con la columna y no
   *  con su posición: quitar una no puede confirmar la sugerida de otra. */
  clave?: string;
}

/** Un dato que se compara además del principal. */
export interface OtroDatoElegido {
  id: number;
  a: ColumnaElegida[];
  b: ColumnaElegida[];
  importancia: Importancia;
}

export interface EstadoAsistente {
  paso: Paso;
  sesion: string | null;
  archivos: Record<Ranura, InfoArchivo | null>;
  columnas: Record<Ranura, string | null>;
  /** Las que se unen a la principal de cada archivo, como un solo texto. */
  unir: Record<Ranura, ColumnaElegida[]>;
  otrosDatos: OtroDatoElegido[];
  /** Opcionales, las dos o ninguna: las que además tienen que coincidir exactas. */
  columnasExactas: Record<Ranura, string | null>;
  perfiles: Record<Ranura, PerfilColumna | null>;
  umbral: number;
  algoritmo: Algoritmo;
  normalizacion: OpcionesNormalizacion;
  permitirMultiples: boolean;
  idTarea: string | null;
  progreso: Progreso | null;
  avisoCruce: string | null;
  resumen: ResumenCruce | null;
  salidaA: string[];
  salidaB: string[];
  /** Lo decidido a mano sobre el resultado, una por fila de A. Vive aquí y se envía con
   *  cada petición: el servidor no la guarda. */
  decisiones: Decision[];
  /** El resultado actual ya se descargó: terminar no pierde nada. */
  descargado: boolean;
  /** La configuración guardada que se está usando, si hay una. */
  configuracion: ConfiguracionEnUso | null;
  error: string | null;
}

export const estadoInicial: EstadoAsistente = {
  paso: 1,
  sesion: null,
  archivos: { a: null, b: null },
  columnas: { a: null, b: null },
  unir: { a: [], b: [] },
  otrosDatos: [],
  columnasExactas: { a: null, b: null },
  perfiles: { a: null, b: null },
  umbral: 85,
  algoritmo: "token_sort_ratio",
  normalizacion: {
    minusculas: true,
    quitar_acentos: true,
    colapsar_espacios: true,
    quitar_puntuacion: true,
    abreviaturas: true,
    equivalencias: [],
  },
  permitirMultiples: true,
  idTarea: null,
  progreso: null,
  avisoCruce: null,
  resumen: null,
  salidaA: [],
  salidaB: [],
  decisiones: [],
  descargado: false,
  configuracion: null,
  error: null,
};

export type Accion =
  | { tipo: "sesion"; valor: string }
  | { tipo: "archivo"; ranura: Ranura; valor: InfoArchivo | null }
  | { tipo: "columna"; ranura: Ranura; valor: string | null }
  | { tipo: "columnaExacta"; ranura: Ranura; valor: string | null }
  | { tipo: "unir"; ranura: Ranura; valor: ColumnaElegida[] }
  | { tipo: "otrosDatos"; valor: OtroDatoElegido[] }
  | { tipo: "perfil"; ranura: Ranura; valor: PerfilColumna | null }
  | { tipo: "umbral"; valor: number }
  | { tipo: "algoritmo"; valor: Algoritmo }
  | { tipo: "normalizacion"; clave: ClaveLimpieza; valor: boolean }
  | { tipo: "equivalencias"; valor: Equivalencia[] }
  | { tipo: "permitirMultiples"; valor: boolean }
  | { tipo: "cruceLanzado"; idTarea: string; aviso: string | null }
  | { tipo: "progreso"; valor: Progreso }
  | { tipo: "cruceCancelado" }
  /** Ya no hay cruce que esperar (no existe, o se dejó de esperar): se suelta. */
  | { tipo: "crucePerdido"; mensaje: string }
  | { tipo: "decisiones"; valor: Decision[] }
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
  | { tipo: "resumen"; valor: ResumenCruce }
  | { tipo: "salida"; ranura: Ranura; valor: string[] }
  | { tipo: "paso"; valor: Paso }
  | { tipo: "error"; valor: string | null }
  | { tipo: "reiniciar" };

export function reductor(estado: EstadoAsistente, accion: Accion): EstadoAsistente {
  switch (accion.tipo) {
    case "sesion":
      return { ...estado, sesion: accion.valor };

    case "archivo": {
      // Cambiar un archivo invalida la columna elegida y cualquier cruce previo.
      const archivos = { ...estado.archivos, [accion.ranura]: accion.valor };
      return {
        ...estado,
        archivos,
        configuracion: olvidarLado(estado.configuracion, accion.ranura),
        columnas: { ...estado.columnas, [accion.ranura]: null },
        // Los selectores se quedan, vacíos: quitarlos cruzaría con menos datos sin decirlo.
        ...cambiarElegidas(estado, accion.ranura, (elegida) => ({ ...elegida, columna: "" })),
        columnasExactas: { ...estado.columnasExactas, [accion.ranura]: null },
        perfiles: { ...estado.perfiles, [accion.ranura]: null },
        idTarea: null,
        progreso: null,
        resumen: null,
        decisiones: [],
        // Sólo la salida del lado que cambió: la del otro sigue valiendo, y
        // con una configuración en uso no se volvería a aplicar.
        salidaA: accion.ranura === "a" ? [] : estado.salidaA,
        salidaB: accion.ranura === "b" ? [] : estado.salidaB,
        error: null,
      };
    }

    case "columna":
      return {
        ...estado,
        // El resultado que hubiera ya no es de estas columnas: dejarlo permitía
        // guardar con él una configuración que no le corresponde.
        ...sinResultado(),
        // Elegir a mano cuenta como confirmar lo que se hubiera sugerido.
        configuracion: confirmar(estado.configuracion, `columna_${accion.ranura}`),
        columnas: { ...estado.columnas, [accion.ranura]: accion.valor },
        ...sinUsar(estado, accion.ranura, accion.valor),
        // La misma columna no puede compararse por parecido y exacta a la vez.
        columnasExactas:
          accion.valor !== null && accion.valor === estado.columnasExactas[accion.ranura]
            ? { ...estado.columnasExactas, [accion.ranura]: null }
            : estado.columnasExactas,
        perfiles: { ...estado.perfiles, [accion.ranura]: null },
      };

    case "columnaExacta":
      return {
        ...estado,
        ...sinResultado(),
        configuracion: confirmar(estado.configuracion, `columna_exacta_${accion.ranura}`),
        ...sinUsar(estado, accion.ranura, accion.valor),
        columnasExactas: { ...estado.columnasExactas, [accion.ranura]: accion.valor },
      };

    case "unir":
    case "otrosDatos": {
      const siguiente = {
        ...estado,
        ...sinResultado(),
        ...(accion.tipo === "unir"
          ? { unir: { ...estado.unir, [accion.ranura]: accion.valor } }
          : { otrosDatos: accion.valor }),
      };
      // La que se cambió o se quitó ya no hay que confirmarla.
      const quedan = new Map(todasLasElegidas(siguiente).map((e) => [e.clave, e.columna]));
      siguiente.configuracion = todasLasElegidas(estado)
        .filter(({ clave, columna }) => clave && quedan.get(clave) !== columna)
        .reduce((enUso, { clave }) => confirmar(enUso, clave!), estado.configuracion);
      return siguiente;
    }

    case "perfil":
      return { ...estado, perfiles: { ...estado.perfiles, [accion.ranura]: accion.valor } };

    case "umbral":
      return { ...estado, umbral: accion.valor };

    case "algoritmo":
      return { ...estado, algoritmo: accion.valor };

    case "normalizacion":
      return {
        ...estado,
        normalizacion: { ...estado.normalizacion, [accion.clave]: accion.valor },
      };

    case "equivalencias":
      return {
        ...estado,
        normalizacion: { ...estado.normalizacion, equivalencias: accion.valor },
      };

    case "permitirMultiples":
      return { ...estado, permitirMultiples: accion.valor };

    case "cruceLanzado":
      return {
        ...estado,
        idTarea: accion.idTarea,
        avisoCruce: accion.aviso,
        progreso: null,
        resumen: null,
        decisiones: [],
        error: null,
      };

    case "progreso":
      // Si el sondeo vuelve a responder, el aviso de una falla pasajera sobra.
      return {
        ...estado,
        progreso: accion.valor,
        error: accion.valor.estado === "error" ? estado.error : null,
      };

    case "decisiones":
      // Lo que se descargó antes ya no es el resultado de ahora.
      return { ...estado, decisiones: accion.valor, descargado: false };

    case "descargado":
      return { ...estado, descargado: true };

    case "configuracionCargada": {
      // Del servidor y no del archivo crudo: un archivo editado a mano puede
      // omitir campos o traer «"false"» como texto.
      const opciones = accion.opciones as {
        umbral: number;
        algoritmo: Algoritmo;
        normalizacion: OpcionesNormalizacion;
        permitir_multiples: boolean;
        importancias?: Importancia[];
      };
      const guardado = accion.valor.archivo.cruce;
      const porResolver = (campo: string, columnas: string[] = []): ColumnaElegida[] =>
        columnas.map((_, indice) => ({ columna: "", clave: claveCampo(campo, indice) }));
      return {
        ...estado,
        ...sinResultado(),
        configuracion: accion.valor,
        // Si la configuración lleva columnas exactas, las pone al resolverse; si no,
        // las que hubiera exigirían algo que ella no pide.
        columnasExactas: { a: null, b: null },
        unir: {
          a: porResolver("unir_a", guardado?.unir_a),
          b: porResolver("unir_b", guardado?.unir_b),
        },
        otrosDatos: (guardado?.otros_datos ?? []).map((dato, numero) => ({
          id: numero + 1,
          a: porResolver(`otros_datos.${numero}.columnas_a`, dato.columnas_a),
          b: porResolver(`otros_datos.${numero}.columnas_b`, dato.columnas_b),
          importancia: opciones.importancias?.[numero] ?? "media",
        })),
        umbral: opciones.umbral,
        algoritmo: opciones.algoritmo,
        normalizacion: opciones.normalizacion,
        permitirMultiples: opciones.permitir_multiples,
      };
    }

    case "configuracionResuelta": {
      if (!estado.configuracion) return estado;
      const { columnas, aplicar } = fusionarResolucion(
        estado.configuracion.columnas,
        accion.columnas,
      );
      const siguiente = { ...estado, configuracion: { ...estado.configuracion, columnas } };
      const resueltas = new Map(aplicar.map((c) => [claveCampo(c.campo, c.indice), c]));
      for (const ranura of ["a", "b"] as const) {
        const comparar = propuesta(
          aplicar.find((c) => c.campo === `columna_${ranura}` && c.indice === null),
        );
        if (comparar !== undefined) {
          siguiente.columnas = { ...siguiente.columnas, [ranura]: comparar };
          siguiente.perfiles = { ...siguiente.perfiles, [ranura]: null };
        }
        const exacta = propuesta(aplicar.find((c) => c.campo === `columna_exacta_${ranura}`));
        if (exacta !== undefined) {
          siguiente.columnasExactas = { ...siguiente.columnasExactas, [ranura]: exacta };
        }
        const usadas = new Set([siguiente.columnas[ranura], siguiente.columnasExactas[ranura]]);
        Object.assign(
          siguiente,
          cambiarElegidas(siguiente, ranura, (elegida) => {
            const suya = elegida.clave ? resueltas.get(elegida.clave) : undefined;
            const columna = suya ? (propuesta(suya) ?? "") : elegida.columna;
            // Dos nombres guardados pueden parecerse a la misma: contaría doble.
            const repetida = columna !== "" && usadas.has(columna);
            usadas.add(columna);
            return { ...elegida, columna: repetida ? "" : columna };
          }),
        );
        if (comparar !== undefined || exacta !== undefined || resueltas.size > 0) {
          Object.assign(siguiente, sinResultado());
          if (siguiente.columnasExactas[ranura] === siguiente.columnas[ranura]) {
            siguiente.columnasExactas = { ...siguiente.columnasExactas, [ranura]: null };
          }
        }
        const salida = aplicar
          .filter((c) => c.campo === `salida_${ranura}`)
          .map(propuesta)
          .filter((nombre): nombre is string => nombre !== undefined);
        // Si no se encontró ninguna, se deja vacía: al terminar el cruce se
        // marcan todas, como sin configuración, y la descarga no se queda
        // sin columnas.
        if (salida.length) {
          if (ranura === "a") siguiente.salidaA = salida;
          else siguiente.salidaB = salida;
        }
      }
      return siguiente;
    }

    case "confirmarSugerencia":
      return { ...estado, configuracion: confirmar(estado.configuracion, accion.clave) };

    case "quitarConfiguracion":
      return { ...estado, configuracion: null };

    case "cruceCancelado":
      // Parar no es un error: se vuelve a los ajustes tal y como estaban.
      return { ...estado, idTarea: null, progreso: null, avisoCruce: null, error: null };

    case "crucePerdido":
      return { ...estado, idTarea: null, progreso: null, avisoCruce: null, error: accion.mensaje };

    case "resumen": {
      // Al terminar el cruce se preseleccionan todas las columnas de ambos
      // archivos: es lo que casi siempre se quiere, y quitar es más fácil que
      // marcar una a una.
      const todasA = estado.archivos.a?.columnas.map((columna) => columna.nombre) ?? [];
      const todasB = estado.archivos.b?.columnas.map((columna) => columna.nombre) ?? [];
      return {
        ...estado,
        resumen: accion.valor,
        error: null,
        descargado: false,
        salidaA: estado.salidaA.length ? estado.salidaA : todasA,
        salidaB: estado.salidaB.length ? estado.salidaB : todasB,
        paso: 4,
      };
    }

    case "salida":
      return accion.ranura === "a"
        ? { ...estado, salidaA: accion.valor }
        : { ...estado, salidaB: accion.valor };

    case "paso":
      return { ...estado, paso: accion.valor, error: null };

    case "error":
      return { ...estado, error: accion.valor };

    case "reiniciar":
      return { ...estadoInicial };
  }
}

/** El cruce está lanzado y todavía no terminó. Mientras tanto no se puede
 *  lanzar otro ni salir del paso, aunque el sondeo esté fallando: la tarea
 *  sigue en el servidor. Se suelta al terminar, al cancelarla o al perderla. */
export function enMarcha(estado: EstadoAsistente): boolean {
  return Boolean(estado.idTarea) && !estado.resumen && estado.progreso?.estado !== "error";
}

/** El mismo tope que el servidor. */
export const MAX_DECISIONES = 5000;

/** Las decisiones con una más, que sustituye a la que hubiera para su fila. */
export function conDecision(actuales: Decision[], nueva: Decision): Decision[] {
  return [...sinDecision(actuales, nueva.indice_a), nueva];
}

export function sinDecision(actuales: Decision[], indiceA: number): Decision[] {
  return actuales.filter((decision) => decision.indice_a !== indiceA);
}

/** Se eligió la columna exacta de un archivo y no la del otro. */
export function faltaUnaExacta(estado: EstadoAsistente): boolean {
  return Boolean(estado.columnasExactas.a) !== Boolean(estado.columnasExactas.b);
}

/** La configuración en uso, sin las columnas de los datos que se quitaron: ya no hay
 *  dónde confirmarlas, y con otro archivo volverían a pedirlo. */
export function configuracionVigente(estado: EstadoAsistente): ConfiguracionEnUso | null {
  if (!estado.configuracion) return null;
  const puestas = new Set(todasLasElegidas(estado).map((elegida) => elegida.clave));
  return {
    ...estado.configuracion,
    columnas: estado.configuracion.columnas.filter(
      ({ campo, indice }) =>
        !(campo.startsWith("unir_") || campo.startsWith("otros_datos.")) ||
        puestas.has(claveCampo(campo, indice)),
    ),
  };
}

export const pendientesDeConfirmar = (estado: EstadoAsistente) =>
  porConfirmar(configuracionVigente(estado), CAMPOS_CRUCE);

const todasLasElegidas = (estado: EstadoAsistente): ColumnaElegida[] => [
  ...estado.unir.a,
  ...estado.unir.b,
  ...estado.otrosDatos.flatMap((dato) => [...dato.a, ...dato.b]),
];

/** Las unidas y las de los otros datos de un archivo, cambiadas una a una y en orden. */
function cambiarElegidas(
  estado: EstadoAsistente,
  ranura: Ranura,
  cambiar: (elegida: ColumnaElegida) => ColumnaElegida,
): Pick<EstadoAsistente, "unir" | "otrosDatos"> {
  return {
    unir: { ...estado.unir, [ranura]: estado.unir[ranura].map(cambiar) },
    otrosDatos: estado.otrosDatos.map((dato) => ({ ...dato, [ranura]: dato[ranura].map(cambiar) })),
  };
}

/** Una columna se usa una sola vez: la que pasa a ser la principal o la exacta deja su
 *  sitio de antes por elegir. */
const sinUsar = (estado: EstadoAsistente, ranura: Ranura, columna: string | null) =>
  cambiarElegidas(estado, ranura, (elegida) =>
    columna !== null && elegida.columna === columna ? { ...elegida, columna: "" } : elegida,
  );

/** Lo que se olvida cuando el resultado deja de corresponder a lo elegido. */
function sinResultado(): Pick<
  EstadoAsistente,
  "idTarea" | "progreso" | "avisoCruce" | "resumen" | "decisiones"
> {
  return { idTarea: null, progreso: null, avisoCruce: null, resumen: null, decisiones: [] };
}

/** Indica si se puede avanzar desde el paso indicado. */
export function puedeAvanzar(estado: EstadoAsistente, paso: Paso): boolean {
  switch (paso) {
    case 1:
      return Boolean(estado.archivos.a && estado.archivos.b);
    case 2:
      return (
        Boolean(estado.columnas.a && estado.columnas.b) &&
        !faltaUnaExacta(estado) &&
        !faltanColumnas(estado) &&
        pendientesDeConfirmar(estado).length === 0 &&
        exactasSinDecidir(estado.configuracion, CAMPOS_CRUCE).length === 0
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

/** Un archivo nuevo en un lado deja otra vez pendientes los campos de ese lado,
 *  para que la configuración se le aplique a él. */
function olvidarLado(
  configuracion: ConfiguracionEnUso | null,
  ranura: "a" | "b",
): ConfiguracionEnUso | null {
  if (!configuracion) return configuracion;
  const delLado = (campo: string) =>
    [
      `columna_${ranura}`,
      `columna_exacta_${ranura}`,
      `salida_${ranura}`,
      `unir_${ranura}`,
      ...otrosCampos(ranura),
    ].includes(campo);
  return {
    ...configuracion,
    columnas: configuracion.columnas.map((c) =>
      delLado(c.campo) ? { ...c, estado: "pendiente", columna: null, parecido: null } : c,
    ),
    confirmadas: configuracion.confirmadas.filter((clave) => !delLado(clave.split(":")[0])),
  };
}

/** Campos de cruce que hay que confirmar si llegan sugeridos. */
export const CAMPOS_CRUCE = [
  "columna_a",
  "columna_b",
  "columna_exacta_a",
  "columna_exacta_b",
  "unir_a",
  "unir_b",
  ...otrosCampos("a"),
  ...otrosCampos("b"),
];

function otrosCampos(ranura: Ranura): string[] {
  return Array.from(
    { length: MAX_OTROS_DATOS },
    (_, numero) => `otros_datos.${numero}.columnas_${ranura}`,
  );
}

export function claveDeColumna(ranura: "a" | "b"): string {
  return claveCampo(`columna_${ranura}`, null);
}
