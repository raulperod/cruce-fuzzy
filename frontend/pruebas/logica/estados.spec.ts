/** La lógica de los pasos, sin navegador ni servidor: qué descarta el resultado que ya
 *  hay y qué lo conserva, y cuándo se puede seguir. Un resultado que sobrevive a un
 *  ajuste es un archivo descargado que no corresponde a lo que se ve en pantalla. */

import { expect, test } from "@playwright/test";

import * as cruzar from "../../src/estado/asistente";
import * as comparar from "../../src/estado/comparar";
import * as consolidar from "../../src/estado/consolidacion";
import * as duplicados from "../../src/estado/duplicados";
import * as limpiar from "../../src/estado/limpiar";
import * as reglas from "../../src/estado/reglas";
import * as revisar from "../../src/estado/revisar";
import * as unir from "../../src/estado/unir";
import { columnasLibres, datosParaEnviar, reparto } from "../../src/servicios/datosCruce";
import type { ColumnaResuelta, ConfiguracionEnUso } from "../../src/tipos/configuracion";

/** Para las pruebas basta una parte de lo que responde el servidor. */
const parte = <T,>(valor: unknown) => valor as T;

const archivo = (nombre: string, ...columnas: string[]) =>
  parte<never>({
    ranura: nombre,
    nombre_mostrado: nombre,
    hoja_activa: null,
    filas: 3,
    columnas: columnas.map((columna) => ({ nombre: columna })),
  });
const RESUMEN = parte<never>({ admite_formato: true, ya_decididos: [] });
const EXTRA = [{ abreviatura: "SEP", significado: "Secretaría" }];

/** Cada acción, sobre un estado con resultado: lo descarta o lo conserva. */
function comprobar<E, A extends { tipo: string }>(
  tarea: string,
  reductor: (estado: E, accion: A) => E,
  conResultado: E,
  queda: (estado: E) => boolean,
  casos: { descartan: A[]; conservan: A[] },
) {
  test.describe(tarea, () => {
    test("parte con resultado", () => expect(queda(conResultado)).toBe(true));
    for (const accion of casos.descartan) {
      test(`descarta el resultado: ${JSON.stringify(accion).slice(0, 90)}`, () => {
        expect(queda(reductor(conResultado, accion))).toBe(false);
      });
    }
    for (const accion of casos.conservan) {
      test(`lo conserva: ${JSON.stringify(accion).slice(0, 90)}`, () => {
        expect(queda(reductor(conResultado, accion))).toBe(true);
      });
    }
  });
}

const CRUCE: cruzar.EstadoAsistente = {
  ...cruzar.estadoInicial,
  archivos: { a: archivo("a", "NOMBRE", "ZONA"), b: archivo("b", "PERSONA", "ZONA") },
  columnas: { a: "NOMBRE", b: "PERSONA" },
  idTarea: "t1",
  resumen: RESUMEN,
  decisiones: [{ indice_a: 0, accion: "usar", indice_b: 1 }],
  salidaA: ["NOMBRE"],
  salidaB: ["ZONA"],
};
// El umbral y la limpieza no están: en Cruzar, un ajuste conserva el resultado y la
// pantalla avisa de que hay que volver a ejecutar.
comprobar<cruzar.EstadoAsistente, cruzar.Accion>(
  "cruzar",
  cruzar.reductor,
  CRUCE,
  (estado) => estado.resumen !== null && estado.idTarea !== null && estado.decisiones.length > 0,
  {
    descartan: [
      { tipo: "archivo", ranura: "a", valor: archivo("otro", "X") },
      { tipo: "columna", ranura: "b", valor: "ZONA" },
      { tipo: "columnaExacta", ranura: "a", valor: "ZONA" },
      { tipo: "unir", ranura: "a", valor: [{ columna: "ZONA" }] },
      { tipo: "otrosDatos", valor: [] },
      { tipo: "cruceLanzado", idTarea: "t2", aviso: null },
    ],
    conservan: [
      { tipo: "umbral", valor: 70 },
      { tipo: "salida", ranura: "a", valor: [] },
      { tipo: "paso", valor: 2 },
      { tipo: "descargado" },
      { tipo: "error", valor: "algo" },
    ],
  },
);

const DUPLICADOS: duplicados.EstadoDuplicados = {
  ...duplicados.estadoInicial,
  archivo: archivo("a", "NOMBRE", "FECHA"),
  columna: "NOMBRE",
  idTarea: "t1",
  resumen: RESUMEN,
};
comprobar<duplicados.EstadoDuplicados, duplicados.Accion>(
  "encontrar duplicados",
  duplicados.reductor,
  DUPLICADOS,
  (estado) => estado.resumen !== null && estado.idTarea !== null,
  {
    descartan: [
      { tipo: "archivo", valor: archivo("otro", "X") },
      { tipo: "columna", valor: "FECHA" },
      { tipo: "columnaExacta", valor: "FECHA" },
      { tipo: "umbral", valor: 80 },
      { tipo: "normalizacion", clave: "quitar_acentos", valor: false },
      { tipo: "equivalencias", valor: EXTRA },
    ],
    conservan: [
      { tipo: "equivalencias", valor: [{ abreviatura: "", significado: "" }] },
      { tipo: "regla", valor: "ultima", columnaFecha: null },
      { tipo: "salida", formato: "csv", filas: "depurado" },
      { tipo: "filtro", valor: "todos" },
      { tipo: "paso", valor: 3 },
    ],
  },
);

const COMPARAR: comparar.EstadoComparar = {
  ...comparar.estadoInicial,
  archivos: { a: archivo("a", "FOLIO", "ZONA"), b: archivo("b", "FOLIO", "ZONA") },
  columnas: parte({ comunes: ["FOLIO", "ZONA"].map((c) => ({ original: c, nueva: c })) }),
  claveOriginal: "FOLIO",
  claveNueva: "FOLIO",
  idTarea: "t1",
  resumen: RESUMEN,
};
comprobar<comparar.EstadoComparar, comparar.Accion>(
  "comparar",
  comparar.reductor,
  COMPARAR,
  (estado) => estado.resumen !== null && estado.idTarea !== null,
  {
    descartan: [
      { tipo: "archivo", ranura: "b", valor: archivo("otro", "X") },
      { tipo: "clave", ranura: "a", valor: "ZONA" },
      { tipo: "opcionClave", clave: "ignorar_acentos", valor: true },
      { tipo: "alternarExcluida", columna: "ZONA" },
      { tipo: "excluirTodas" },
    ],
    conservan: [{ tipo: "vista", valor: "cambios", columna: "ZONA" }, { tipo: "paso", valor: 2 }],
  },
);

const UNIR: unir.EstadoUnir = {
  ...unir.estadoInicial,
  archivos: [archivo("uno", "A"), archivo("dos", "A")],
  idTarea: "t1",
  resumen: RESUMEN,
};
comprobar<unir.EstadoUnir, unir.Accion>(
  "unir",
  unir.reductor,
  UNIR,
  (estado) => estado.resumen !== null && estado.idTarea !== null,
  {
    descartan: [
      { tipo: "archivoAnadido", valor: archivo("tres", "A") },
      { tipo: "archivoCambiado", valor: archivo("uno", "B") },
      { tipo: "archivoQuitado", ranura: "uno" },
      { tipo: "mover", ranura: "uno", direccion: 1 },
      { tipo: "conOrigen", valor: false },
    ],
    conservan: [
      // Ya es el primero: no se mueve nada.
      { tipo: "mover", ranura: "uno", direccion: -1 },
      { tipo: "formato", valor: "csv" },
    ],
  },
);

const LIMPIAR: limpiar.EstadoLimpiar = {
  ...limpiar.estadoInicial,
  archivo: archivo("a", "NOMBRE", "ZONA"),
  columnas: parte(["NOMBRE", "ZONA"].map((nombre) => ({ nombre, limpiable: true }))),
  elegidas: [{ nombre: "ZONA", ...limpiar.OPCIONES_POR_DEFECTO }],
  idTarea: "t1",
  resultado: RESUMEN,
};
comprobar<limpiar.EstadoLimpiar, limpiar.Accion>(
  "limpiar",
  limpiar.reductor,
  LIMPIAR,
  (estado) => estado.resultado !== null && estado.idTarea !== null,
  {
    descartan: [
      { tipo: "archivo", valor: archivo("otro", "X") },
      { tipo: "marcar", nombre: "NOMBRE", marcada: true },
      { tipo: "opcion", nombre: "ZONA", cambio: { quitar_acentos: true } },
    ],
    conservan: [{ tipo: "paso", valor: 2 }, { tipo: "descargado" }],
  },
);

const REVISAR: revisar.EstadoRevisar = {
  ...revisar.estadoInicial,
  archivo: archivo("a", "CURP", "NOMBRE"),
  propuestas: parte({ copia: true, columnas: [{ nombre: "CURP" }, { nombre: "NOMBRE" }] }),
  idTarea: "t1",
  resumen: RESUMEN,
};
comprobar<revisar.EstadoRevisar, revisar.Accion>(
  "revisar",
  revisar.reductor,
  REVISAR,
  (estado) => estado.resumen !== null && estado.idTarea !== null,
  {
    descartan: [
      { tipo: "archivo", valor: archivo("otro", "X") },
      { tipo: "columna", nombre: "CURP", cambio: { revision: "curp" } },
      { tipo: "comparar", dato: "curp", valor: "CURP" },
    ],
    conservan: [{ tipo: "salida", valor: "lista" }, { tipo: "paso", valor: 2 }],
  },
);

const CONSOLIDAR: consolidar.EstadoConsolidar = {
  ...consolidar.estadoInicialConsolidar,
  base: archivo("base", "FOLIO", "ZONA"),
  aportaciones: [archivo("uno", "FOLIO", "ZONA")],
  claveBase: "FOLIO",
  claveAportacion: "FOLIO",
  parejas: [{ destino: "ZONA", origen: "ZONA" }],
  resumen: RESUMEN,
  exclusiones: new Set(["3|ZONA"]),
  conflictos: { "4|ZONA": "uno" },
};
comprobar<consolidar.EstadoConsolidar, consolidar.AccionConsolidar>(
  "consolidar",
  consolidar.reductorConsolidar,
  CONSOLIDAR,
  (estado) =>
    estado.resumen !== null && estado.exclusiones.size > 0 && "4|ZONA" in estado.conflictos,
  {
    descartan: [
      { tipo: "base", valor: archivo("otra", "X") },
      { tipo: "aportaciones", valor: [] },
      { tipo: "claveBase", valor: "ZONA" },
      { tipo: "claveAportacion", valor: "ZONA" },
      { tipo: "parejas", valor: [] },
      { tipo: "opcionClave", clave: "ignorar_acentos", valor: true },
      { tipo: "permitirBorrado", valor: true },
      { tipo: "aplicarClaveRepetidaBase", valor: true },
    ],
    conservan: [
      { tipo: "alternarExclusion", identificador: "9|ZONA" },
      { tipo: "resolverConflicto", identificador: "5|ZONA", origen: "uno" },
      { tipo: "paso", valor: 3 },
    ],
  },
);

test.describe("consolidar: deshacer", () => {
  const aplicado = consolidar.reductorConsolidar(CONSOLIDAR, {
    tipo: "aplicado",
    resultado: parte({ version: 1 }),
    bitacora: [],
    base: null,
  });

  test("al aplicar se vacía el informe y queda por descargar", () => {
    expect(aplicado.resumen).toBeNull();
    expect(aplicado.aportaciones).toEqual([]);
    expect(aplicado.version).not.toBe(aplicado.versionDescargada);
  });

  test("deshacer recupera las decisiones, y recalcular no las tira", () => {
    const deshecho = consolidar.reductorConsolidar(aplicado, {
      tipo: "deshecho",
      estado: parte({ base: CONSOLIDAR.base, aportaciones: CONSOLIDAR.aportaciones, version: 0, bitacora: [] }),
    });
    const otraVez = consolidar.reductorConsolidar(deshecho, {
      tipo: "resumen",
      valor: RESUMEN,
      conservarDecisiones: true,
    });
    expect([...otraVez.exclusiones]).toEqual(["3|ZONA"]);
    expect(otraVez.conflictos).toEqual({ "4|ZONA": "uno" });
  });
});

test.describe("respuestas que llegan tarde", () => {
  test("limpiar: una vista previa de otros ajustes no vale", () => {
    const pedida = limpiar.firmaPeticion(LIMPIAR);
    const cambiado = limpiar.reductor(LIMPIAR, { tipo: "marcar", nombre: "NOMBRE", marcada: true });
    const valor = parte<never>({ total_cambian: 5 });
    expect(limpiar.reductor(cambiado, { tipo: "previa", firma: pedida, valor }).previa).toBeNull();
    const vigente = limpiar.reductor(LIMPIAR, { tipo: "previa", firma: pedida, valor });
    expect(limpiar.previaVigente(vigente)).toBe(true);
    expect(limpiar.puedeAvanzar(vigente, 2)).toBe(true);
  });

  test("reglas: una revisión de otras reglas no deja seguir", () => {
    const con = (reglas_: unknown[]) =>
      reglas.reductor(
        { ...reglas.estadoInicial, archivo: archivo("a", "ZONA"), columnas: ["ZONA"] },
        { tipo: "reglas", reglas: parte(reglas_), columnasCaptura: [] },
      );
    const antes = con([{ columna: "ZONA", tipo: "lista" }]);
    const ahora = con([{ columna: "ZONA", tipo: "entero" }]);
    const respuesta = {
      tipo: "revision" as const,
      firma: reglas.firmaReglas(antes),
      valor: parte<never>({ avisos: [] }),
      error: null,
    };
    expect(reglas.puedeAvanzar(reglas.reductor(ahora, respuesta), 2)).toBe(false);
    expect(reglas.puedeAvanzar(reglas.reductor(antes, respuesta), 2)).toBe(true);
  });

  test("revisar: el progreso de otra tarea se ignora", () => {
    const valor = parte<never>({ id_tarea: "vieja", estado: "error" });
    expect(revisar.reductor(REVISAR, { tipo: "progreso", valor })).toBe(REVISAR);
  });
});

test.describe("cuándo se puede seguir", () => {
  test("cruzar: la exacta va en los dos archivos o en ninguno", () => {
    expect(cruzar.puedeAvanzar(CRUCE, 2)).toBe(true);
    const una = cruzar.reductor(CRUCE, { tipo: "columnaExacta", ranura: "a", valor: "ZONA" });
    expect(cruzar.puedeAvanzar(una, 2)).toBe(false);
    const dos = cruzar.reductor(una, { tipo: "columnaExacta", ranura: "b", valor: "ZONA" });
    expect(cruzar.puedeAvanzar(dos, 2)).toBe(true);
  });

  test("la misma columna no se compara por parecido y exacta a la vez", () => {
    const exacta = cruzar.reductor(CRUCE, { tipo: "columnaExacta", ranura: "a", valor: "ZONA" });
    const misma = cruzar.reductor(exacta, { tipo: "columna", ranura: "a", valor: "ZONA" });
    expect(misma.columnasExactas.a).toBeNull();
  });

  test("una tarea en marcha se suelta al fallar, y no antes", () => {
    const lanzado = cruzar.reductor(CRUCE, { tipo: "cruceLanzado", idTarea: "t2", aviso: null });
    expect(cruzar.enMarcha(lanzado)).toBe(true);
    const fallo = parte<never>({ estado: "error" });
    expect(cruzar.enMarcha(cruzar.reductor(lanzado, { tipo: "progreso", valor: fallo }))).toBe(false);
  });

  test("comparar: hace falta alguna columna además de la clave", () => {
    expect(comparar.puedeComparar(COMPARAR)).toBe(true);
    const ninguna = comparar.reductor(COMPARAR, { tipo: "excluirTodas" });
    expect(comparar.puedeComparar(ninguna)).toBe(false);
  });

  test("unir: dos archivos como mínimo", () => {
    expect(unir.puedeAvanzar(UNIR, 1)).toBe(true);
    const uno = unir.reductor(UNIR, { tipo: "archivoQuitado", ranura: "uno" });
    expect(unir.puedeAvanzar(uno, 1)).toBe(false);
  });

  test("revisar: un rango de fechas al revés no se envía", () => {
    const fecha = { revision: "fecha" as const, obligatoria: false, sin_repetir: false, permitir_futuras: false };
    expect(revisar.rangoAlReves({ ...fecha, desde: "2026-02-01", hasta: "2026-01-01" })).toBe(true);
    expect(revisar.rangoAlReves({ ...fecha, desde: "2026-01-01", hasta: "2026-02-01" })).toBe(false);
  });
});

test.describe("configuraciones guardadas", () => {
  const campo = (estado: string, columna: string | null) =>
    parte<ColumnaResuelta>({ campo: "columna", indice: null, guardada: "NOMBRE", estado, columna, parecido: 90 });
  const cargada = duplicados.reductor(
    { ...DUPLICADOS, columna: null },
    {
      tipo: "configuracionCargada",
      valor: parte<ConfiguracionEnUso>({ columnas: [campo("pendiente", null)], confirmadas: [] }),
      opciones: { umbral: 77, algoritmo: "ratio", normalizacion: DUPLICADOS.normalizacion, regla: "primera" },
    },
  );
  const resuelta = (estado: string, columna: string | null) =>
    duplicados.reductor(cargada, { tipo: "configuracionResuelta", columnas: [campo(estado, columna)] });

  test("pone sus opciones y descarta el resultado que hubiera", () => {
    expect([cargada.umbral, cargada.regla, cargada.resumen]).toEqual([77, "primera", null]);
  });

  test("una columna encontrada deja seguir", () => {
    expect(duplicados.puedeAvanzar(resuelta("encontrada", "NOMBRE"), 2)).toBe(true);
  });

  test("una sólo parecida hay que confirmarla", () => {
    const sugerida = resuelta("sugerida", "NOMBRES");
    expect(sugerida.columna).toBe("NOMBRES");
    expect(duplicados.puedeAvanzar(sugerida, 2)).toBe(false);
    const confirmada = duplicados.reductor(sugerida, { tipo: "columna", valor: "NOMBRES" });
    expect(duplicados.puedeAvanzar(confirmada, 2)).toBe(true);
  });

  test("con otro archivo se vuelve a aplicar desde cero", () => {
    const otro = duplicados.reductor(resuelta("encontrada", "NOMBRE"), {
      tipo: "archivo",
      valor: archivo("otro", "X"),
    });
    expect(otro.configuracion?.columnas.map((c) => c.estado)).toEqual(["pendiente"]);
  });
});

test.describe("cruzar por varios datos", () => {
  const lado = (nombre: string) => archivo(nombre, "NOMBRE", "MATERNO", "ZONA", "CALLE");
  const ZONA: cruzar.OtroDatoElegido = {
    id: 1,
    a: [{ columna: "ZONA" }],
    b: [{ columna: "ZONA" }],
    importancia: "media",
  };
  const VARIOS: cruzar.EstadoAsistente = {
    ...CRUCE,
    archivos: { a: lado("a"), b: lado("b") },
    columnas: { a: "NOMBRE", b: "NOMBRE" },
    otrosDatos: [ZONA],
  };
  const hacer = (estado: cruzar.EstadoAsistente, ...acciones: cruzar.Accion[]) =>
    acciones.reduce(cruzar.reductor, estado);

  test("el reparto suma siempre 100", () => {
    expect(reparto(["baja"])).toEqual([80, 20]);
    expect(reparto(["media"])).toEqual([67, 33]);
    expect(reparto(["alta"])).toEqual([57, 43]);
    for (const a of ["baja", "media", "alta"] as const) {
      for (const b of ["baja", "media", "alta"] as const) {
        expect(reparto([a, b, b]).reduce((x, y) => x + y)).toBe(100);
      }
    }
  });

  test("se envía lo elegido, y sin nada más que el principal, listas vacías", () => {
    expect(datosParaEnviar(CRUCE)).toEqual({ unir_a: [], unir_b: [], otros_datos: [] });
    const unido = hacer(VARIOS, { tipo: "unir", ranura: "a", valor: [{ columna: "MATERNO" }] });
    expect(datosParaEnviar(unido)).toEqual({
      unir_a: ["MATERNO"],
      unir_b: [],
      otros_datos: [{ columnas_a: ["ZONA"], columnas_b: ["ZONA"], importancia: "media" }],
    });
  });

  test("una columna ya usada no se ofrece en otro sitio", () => {
    expect(columnasLibres(VARIOS, "a", "").map((c) => c.nombre)).toEqual(["MATERNO", "CALLE"]);
    expect(columnasLibres(VARIOS, "a", "ZONA").map((c) => c.nombre)).toContain("ZONA");
  });

  test("elegirla de principal o de exacta la quita de donde estaba, y hay que elegir otra", () => {
    expect(cruzar.puedeAvanzar(VARIOS, 2)).toBe(true);
    for (const tipo of ["columna", "columnaExacta"] as const) {
      const estado = hacer(VARIOS, { tipo, ranura: "a", valor: "ZONA" });
      expect(estado.otrosDatos[0].a[0].columna).toBe("");
      expect(estado.otrosDatos[0].b[0].columna).toBe("ZONA");
      expect(cruzar.puedeAvanzar(estado, 2)).toBe(false);
    }
  });

  test("otro archivo no cruza en silencio con menos datos", () => {
    const estado = hacer(
      VARIOS,
      { tipo: "unir", ranura: "a", valor: [{ columna: "MATERNO" }] },
      { tipo: "archivo", ranura: "a", valor: lado("otro") },
      { tipo: "columna", ranura: "a", valor: "NOMBRE" },
    );
    expect(estado.unir.a).toEqual([{ columna: "" }]);
    expect(estado.otrosDatos[0]).toMatchObject({ a: [{ columna: "" }], b: [{ columna: "ZONA" }] });
    expect(cruzar.puedeAvanzar(estado, 2)).toBe(false);
    const sin = hacer(
      estado,
      { tipo: "unir", ranura: "a", valor: [] },
      { tipo: "otrosDatos", valor: [] },
    );
    expect(cruzar.puedeAvanzar(sin, 2)).toBe(true);
  });

  const resuelta = (campo: string, indice: number | null, estado: string, columna: string | null) =>
    parte<ColumnaResuelta>({ campo, indice, guardada: "X", estado, columna, parecido: 90 });
  const PRINCIPALES = [
    resuelta("columna_a", null, "encontrada", "NOMBRE"),
    resuelta("columna_b", null, "encontrada", "NOMBRE"),
  ];
  const conConfiguracion = (...columnas: ColumnaResuelta[]) =>
    hacer(
      { ...VARIOS, otrosDatos: [ZONA, { ...ZONA, id: 2 }] },
      {
        tipo: "configuracionCargada",
        valor: parte<ConfiguracionEnUso>({
          nombre: "c",
          archivo: {
            cruce: {
              unir_a: ["X"],
              otros_datos: [{ columnas_a: ["X"], columnas_b: ["X", "X"], importancia: "alta" }],
            },
          },
          columnas: [],
          confirmadas: [],
        }),
        opciones: { umbral: 80, algoritmo: "ratio", normalizacion: {}, permitir_multiples: true, importancias: ["alta"] },
      },
      { tipo: "configuracionResuelta", columnas: [...PRINCIPALES, ...columnas] },
    );
  const TODAS = [
    resuelta("unir_a", 0, "encontrada", "MATERNO"),
    resuelta("otros_datos.0.columnas_a", 0, "encontrada", "ZONA"),
    resuelta("otros_datos.0.columnas_b", 0, "encontrada", "CALLE"),
    resuelta("otros_datos.0.columnas_b", 1, "encontrada", "ZONA"),
  ];

  test("una configuración sustituye los datos por los suyos", () => {
    const estado = conConfiguracion(...TODAS);
    expect(datosParaEnviar(estado)).toEqual({
      unir_a: ["MATERNO"],
      unir_b: [],
      otros_datos: [{ columnas_a: ["ZONA"], columnas_b: ["CALLE", "ZONA"], importancia: "alta" }],
    });
    expect(cruzar.puedeAvanzar(estado, 2)).toBe(true);
  });

  test("si le falta una columna, se elige otra o se quita", () => {
    const [unir_, a, calle] = TODAS;
    const falta = resuelta("otros_datos.0.columnas_b", 1, "ausente", null);
    const estado = conConfiguracion(unir_, a, calle, falta);
    expect(cruzar.puedeAvanzar(estado, 2)).toBe(false);
    const [dato] = estado.otrosDatos;
    const sin = hacer(estado, { tipo: "otrosDatos", valor: [{ ...dato, b: dato.b.slice(0, 1) }] });
    expect(cruzar.puedeAvanzar(sin, 2)).toBe(true);
  });

  test("una sugerida se confirma, y quitar otra no la da por confirmada", () => {
    const [unir_, a, calle, zona] = TODAS;
    const dudosa = { ...zona, estado: "sugerida" as const };
    const estado = conConfiguracion(unir_, a, calle, dudosa);
    expect(cruzar.puedeAvanzar(estado, 2)).toBe(false);
    const [dato] = estado.otrosDatos;
    const sinCalle = hacer(estado, { tipo: "otrosDatos", valor: [{ ...dato, b: dato.b.slice(1) }] });
    expect(sinCalle.otrosDatos[0].b).toMatchObject([{ columna: "ZONA" }]);
    expect(cruzar.puedeAvanzar(sinCalle, 2)).toBe(false);
    const otra = hacer(estado, {
      tipo: "otrosDatos",
      valor: [{ ...dato, b: [dato.b[0], { ...dato.b[1], columna: "MATERNO" }] }],
    });
    expect(cruzar.puedeAvanzar(otra, 2)).toBe(true);
  });

  test("la sugerida de un dato que se quitó no pide confirmación, ni con otro archivo", () => {
    const [unir_, a, calle, zona] = TODAS;
    const dudosa = { ...zona, estado: "sugerida" as const };
    const estado = hacer(
      conConfiguracion(unir_, a, calle, zona),
      { tipo: "otrosDatos", valor: [] },
      { tipo: "archivo", ranura: "b", valor: lado("otro") },
      { tipo: "configuracionResuelta", columnas: [...PRINCIPALES, unir_, a, calle, dudosa] },
    );
    expect(estado.otrosDatos).toEqual([]);
    expect(cruzar.puedeAvanzar(estado, 2)).toBe(true);
    expect(cruzar.pendientesDeConfirmar(estado)).toEqual([]);
  });

  test("con otro archivo, la configuración vuelve a poner sus columnas", () => {
    const estado = hacer(
      conConfiguracion(...TODAS),
      { tipo: "archivo", ranura: "b", valor: lado("otro") },
      { tipo: "configuracionResuelta", columnas: [...PRINCIPALES, ...TODAS] },
    );
    expect(estado.otrosDatos[0].b.map((c) => c.columna)).toEqual(["CALLE", "ZONA"]);
    expect(cruzar.puedeAvanzar(estado, 2)).toBe(true);
  });
});
