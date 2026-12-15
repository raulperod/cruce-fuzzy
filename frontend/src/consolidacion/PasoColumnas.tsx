import { ArrowLeft, ListChecks } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";

import Alerta from "../componentes/Alerta";
import Interruptor from "../componentes/Interruptor";
import Tarjeta from "../componentes/Tarjeta";
import type { AccionConsolidar, EstadoConsolidar } from "../estado/consolidacion";
import OpcionesClave from "../componentes/OpcionesClave";
import { MarcaColumna } from "../componentes/Configuracion";
import { buscarCampo, claveCampo } from "../servicios/configuracion";

interface Props {
  estado: EstadoConsolidar;
  despachar: (accion: AccionConsolidar) => void;
}

const PALABRAS_CLAVE = ["id", "clave", "key", "llave", "folio", "curp", "rfc", "expediente"];
const PALABRAS_CONTADOR = ["num", "no", "numero", "consecutivo"];

/** Compara por **palabras** del nombre, no por subcadenas.
 *
 * Buscar "id" dentro del texto daría por buena una columna como
 * "nombre_detenido_corporacion", que no es ninguna clave.
 */
function contiene(nombre: string, palabras: string[]): boolean {
  const partes = nombre.toLowerCase().split(/[^a-záéíóúñ0-9]+/i);
  return partes.some((parte) => palabras.includes(parte));
}

export default function PasoColumnas({ estado, despachar }: Props) {
  const columnasBase = useMemo(
    () => estado.base?.columnas.map((columna) => columna.nombre) ?? [],
    [estado.base],
  );
  // Sólo cuentan las columnas que existen en TODOS los archivos devueltos: el
  // backend exige que la columna de origen esté en cada uno, así que ofrecer
  // una que falte en el segundo archivo llevaría a un error al calcular.
  const columnasDevueltas = useMemo(() => {
    const [primera, ...resto] = estado.aportaciones;
    if (!primera) return [];
    const nombres = primera.columnas.map((columna) => columna.nombre);
    if (resto.length === 0) return nombres;
    const comunes = resto.map(
      (archivo) => new Set(archivo.columnas.map((columna) => columna.nombre)),
    );
    return nombres.filter((nombre) => comunes.every((columnas) => columnas.has(nombre)));
  }, [estado.aportaciones]);

  // Los archivos devueltos salieron del mismo base, así que lo más probable es
  // que la clave se llame igual en los dos. Pero no vale la primera columna
  // común: hay que elegir una que **identifique cada fila**. Una columna como
  // "ENTIDAD", con el mismo valor en todas, dejaría fuera el archivo entero.
  useEffect(() => {
    if (estado.claveBase || !estado.base || estado.configuracion) return;
    const filas = estado.base.filas;
    const candidatas = estado.base.columnas
      .filter((columna) => columnasDevueltas.includes(columna.nombre))
      .map((columna) => ({
        nombre: columna.nombre,
        // Cuanto más se acerque a un valor distinto por fila, mejor clave es.
        // El nombre desempata: "id_key" o "folio" son claves de verdad, mientras
        // que "num" suele ser un simple contador de filas.
        puntuacion:
          (filas > 0 ? columna.unicos / filas : 0) +
          (contiene(columna.nombre, PALABRAS_CLAVE) ? 0.15 : 0) +
          (contiene(columna.nombre, PALABRAS_CONTADOR) ? 0.05 : 0),
      }))
      .sort((una, otra) => otra.puntuacion - una.puntuacion);

    const mejor = candidatas[0];
    if (mejor && mejor.puntuacion >= 0.95) {
      despachar({ tipo: "claveBase", valor: mejor.nombre });
      despachar({ tipo: "claveAportacion", valor: mejor.nombre });
    }
  }, [estado.claveBase, estado.base, columnasDevueltas, despachar]);

  const estructurasDistintas = estado.aportaciones.filter(
    (archivo) =>
      !estado.claveAportacion ||
      !archivo.columnas.some((columna) => columna.nombre === estado.claveAportacion),
  );

  const devueltasDisponibles = useMemo(() => new Set(columnasDevueltas), [columnasDevueltas]);

  // Todas las columnas del base salvo la clave: no tiene sentido "actualizar"
  // la columna que se usa para emparejar las filas.
  const columnasActualizables = useMemo(
    () => columnasBase.filter((nombre) => nombre !== estado.claveBase),
    [columnasBase, estado.claveBase],
  );

  const parejaPorDestino = useMemo(() => {
    const mapa = new Map<string, string>();
    for (const pareja of estado.parejas) mapa.set(pareja.destino, pareja.origen);
    return mapa;
  }, [estado.parejas]);

  const coincidencias = useMemo(
    () => columnasActualizables.filter((nombre) => devueltasDisponibles.has(nombre)),
    [columnasActualizables, devueltasDisponibles],
  );
  const seleccionadas = columnasActualizables.filter((nombre) => parejaPorDestino.has(nombre));

  // --- Configuración guardada --------------------------------------------
  const confirmarSugerencia = (clave: string) =>
    despachar({ tipo: "confirmarSugerencia", clave });
  /** Lo que la configuración dice de la pareja cuyo destino es esta columna. */
  const configuracionDe = (destino: string) => {
    const enDestino = estado.configuracion?.columnas.find(
      (c) => c.campo === "parejas.destino" && c.columna === destino,
    );
    return {
      destino: enDestino,
      origen: enDestino
        ? buscarCampo(estado.configuracion, "parejas.origen", enDestino.indice)
        : undefined,
    };
  };
  const destinosAusentes = (estado.configuracion?.columnas ?? [])
    .filter((c) => c.campo === "parejas.destino" && c.estado === "ausente")
    .map((c) => c.guardada);

  /** Marca o desmarca una columna del archivo base.
   *
   * Al marcarla, si hay una columna con el mismo nombre en el archivo
   * devuelto se usa de origen sin preguntar (es el caso normal) y sólo hace
   * falta abrir un desplegable para las columnas que de verdad lo requieren.
   */
  function alternarColumna(destino: string) {
    if (parejaPorDestino.has(destino)) {
      // Quitar la pareja también es decidir sobre lo que se hubiera sugerido.
      const { destino: enDestino, origen } = configuracionDe(destino);
      for (const columna of [enDestino, origen]) {
        if (columna) confirmarSugerencia(claveCampo(columna.campo, columna.indice));
      }
      despachar({
        tipo: "parejas",
        valor: estado.parejas.filter((pareja) => pareja.destino !== destino),
      });
    } else {
      const origenPorDefecto = devueltasDisponibles.has(destino) ? destino : "";
      despachar({
        tipo: "parejas",
        valor: [...estado.parejas, { destino, origen: origenPorDefecto }],
      });
    }
  }

  function actualizarOrigen(destino: string, origen: string) {
    despachar({
      tipo: "parejas",
      valor: estado.parejas.map((pareja) =>
        pareja.destino === destino ? { ...pareja, origen } : pareja,
      ),
    });
  }

  /** Marca de una vez todas las columnas cuyo nombre coincide, sin tocar las
   *  que ya se hubieran marcado a mano con otro origen. */
  function marcarCoincidencias() {
    const yaMarcadas = new Set(estado.parejas.map((pareja) => pareja.destino));
    const nuevas = coincidencias
      .filter((nombre) => !yaMarcadas.has(nombre))
      .map((nombre) => ({ destino: nombre, origen: nombre }));
    if (nuevas.length > 0) {
      despachar({ tipo: "parejas", valor: [...estado.parejas, ...nuevas] });
    }
  }

  // La primera vez que se llega aquí sin nada marcado, se marcan solas las
  // columnas que se llaman igual en los dos lados: es lo que casi siempre se
  // quiere, y desmarcar una es más fácil que descubrir el botón.
  const autoMarcado = useRef(false);
  useEffect(() => {
    if (
      autoMarcado.current ||
      !estado.claveBase ||
      coincidencias.length === 0 ||
      estado.configuracion
    )
      return;
    autoMarcado.current = true;
    if (estado.parejas.length === 0) marcarCoincidencias();
  }, [estado.claveBase, coincidencias]);

  /** La clave tiene que identificar cada fila: si se repite, esas filas quedan
   *  fuera porque no se puede saber a cuál corresponde el dato devuelto. */
  const avisoClave = (() => {
    if (!estado.claveBase || !estado.base) return null;
    const columna = estado.base.columnas.find((c) => c.nombre === estado.claveBase);
    if (!columna) return null;
    const filas = estado.base.filas;
    const aprox = columna.unicos_exactos ? "" : " (aproximadamente)";

    if (columna.unicos <= 1 && filas > 1) {
      return {
        tono: "error" as const,
        titulo: "Esta columna no sirve como clave",
        texto: `«${columna.nombre}» tiene el mismo valor en las ${filas} filas${aprox}. No se puede saber a qué fila corresponde cada dato devuelto, así que no se actualizaría ninguna. Elija una columna que identifique cada registro.`,
        permiteAplicarATodas: false,
      };
    }
    if (columna.unicos < filas) {
      const repetidas = filas - columna.unicos;
      return {
        tono: "aviso" as const,
        titulo: "La clave se repite en algunas filas",
        texto: estado.aplicarClaveRepetidaBase
          ? `«${columna.nombre}» tiene ${columna.unicos} valores distintos en ${filas} filas${aprox}: hay unas ${repetidas} repetidas. Se escribirá el mismo dato devuelto en todas las filas que compartan cada clave repetida.`
          : `«${columna.nombre}» tiene ${columna.unicos} valores distintos en ${filas} filas${aprox}: hay unas ${repetidas} repetidas. Las filas con clave repetida se dejarán fuera y se le informará de cuántas.`,
        permiteAplicarATodas: true,
      };
    }
    if (columna.no_nulos < filas) {
      return {
        tono: "aviso" as const,
        titulo: "Hay filas sin clave",
        texto: `${filas - columna.no_nulos} filas del archivo base no tienen valor en «${columna.nombre}» y no se podrán emparejar.`,
        permiteAplicarATodas: false,
      };
    }
    return {
      tono: "exito" as const,
      titulo: "La clave identifica cada fila",
      texto: `«${columna.nombre}» tiene un valor distinto en cada una de las ${filas} filas${aprox}.`,
      permiteAplicarATodas: false,
    };
  })();

  return (
    <div className="flex flex-col gap-5">
      {estructurasDistintas.length > 0 && estado.claveAportacion && (
        <Alerta tono="aviso" titulo="Hay archivos con otra estructura">
          {estructurasDistintas.map((a) => a.nombre_mostrado).join(", ")} no tiene la columna
          «{estado.claveAportacion}». Quítelos o elija una clave que exista en todos.
        </Alerta>
      )}

      <Tarjeta
        titulo="Columna que identifica cada fila"
        descripcion="Es la que empareja una fila del archivo base con la del archivo devuelto. El emparejamiento es exacto."
      >
        <div className="grid items-end gap-4 md:grid-cols-[1fr_auto_1fr]">
          <label className="block">
            <span className="text-[0.8125rem] font-medium text-tenue">
              En el archivo base
            </span>
            <select
              value={estado.claveBase ?? ""}
              onChange={(evento) =>
                despachar({ tipo: "claveBase", valor: evento.target.value || null })
              }
              className="mt-1.5 w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2.5 text-sm font-medium"
            >
              <option value="">Seleccione una columna…</option>
              {columnasBase.map((nombre) => (
                <option key={nombre} value={nombre}>
                  {nombre}
                </option>
              ))}
            </select>
            <MarcaColumna
              columna={buscarCampo(estado.configuracion, "columna_clave_base")}
              enUso={estado.configuracion}
              valor={estado.claveBase}
              onConfirmar={confirmarSugerencia}
            />
          </label>

          <span className="hidden pb-3 text-tenue md:block">
            <ArrowLeft size={16} className="rotate-180" />
          </span>

          <label className="block">
            <span className="text-[0.8125rem] font-medium text-tenue">
              En los archivos devueltos
            </span>
            <select
              value={estado.claveAportacion ?? ""}
              onChange={(evento) =>
                despachar({ tipo: "claveAportacion", valor: evento.target.value || null })
              }
              className="mt-1.5 w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2.5 text-sm font-medium"
            >
              <option value="">Seleccione una columna…</option>
              {columnasDevueltas.map((nombre) => (
                <option key={nombre} value={nombre}>
                  {nombre}
                </option>
              ))}
            </select>
            <MarcaColumna
              columna={buscarCampo(estado.configuracion, "columna_clave_aportacion")}
              enUso={estado.configuracion}
              valor={estado.claveAportacion}
              onConfirmar={confirmarSugerencia}
            />
          </label>
        </div>

        {avisoClave && (
          <div className="mt-4">
            <Alerta tono={avisoClave.tono} titulo={avisoClave.titulo}>
              {avisoClave.texto}
            </Alerta>
            {avisoClave.permiteAplicarATodas && (
              <div className="desplegar mt-2 rounded-xl bg-relleno/50 px-4">
                <Interruptor
                  etiqueta="Escribir igual en todas las filas con esta clave repetida"
                  ayuda="En vez de dejarlas fuera, el dato devuelto se aplicará a cada fila que comparta la clave. Actívelo sólo si sabe que son el mismo registro capturado más de una vez: si en realidad son expedientes distintos, esto escribiría en el que no es."
                  activo={estado.aplicarClaveRepetidaBase}
                  onCambio={(valor) => despachar({ tipo: "aplicarClaveRepetidaBase", valor })}
                />
              </div>
            )}
          </div>
        )}

        <div className="mt-6">
          <p className="text-[0.8125rem] font-medium text-tenue">
            Al comparar la clave, tolerar estas diferencias
          </p>
          <OpcionesClave
            valores={estado.opcionesClave}
            onCambio={(clave, valor) => despachar({ tipo: "opcionClave", clave, valor })}
          />
        </div>
      </Tarjeta>

      <Tarjeta
        titulo="Columnas que se van a actualizar"
        descripcion="El valor del archivo devuelto reemplaza al del archivo base. Marque las columnas que quiere actualizar."
        accion={
          <button
            type="button"
            onClick={marcarCoincidencias}
            disabled={coincidencias.length === 0}
            className="pulsable flex items-center gap-1.5 rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno disabled:cursor-not-allowed disabled:text-tenue disabled:hover:bg-transparent"
          >
            <ListChecks size={14} />
            Marcar coincidencias
          </button>
        }
      >
        {columnasActualizables.length === 0 ? (
          <p className="py-4 text-center text-sm text-tenue">
            El archivo base no tiene más columnas aparte de la clave.
          </p>
        ) : (
          <>
            <p className="pie mb-2 tabular-nums">
              {seleccionadas.length} de {columnasActualizables.length} seleccionadas
              {coincidencias.length > 0 &&
                ` · ${coincidencias.length} coinciden por nombre con el archivo devuelto`}
            </p>
            <ul className="flex max-h-96 flex-col gap-1 overflow-y-auto">
              {columnasActualizables.map((nombre) => {
                const marcada = parejaPorDestino.has(nombre);
                const origenActual = parejaPorDestino.get(nombre) ?? "";
                const coincide = devueltasDisponibles.has(nombre);
                return (
                  <li
                    key={nombre}
                    className={`flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg px-2.5 py-2 transition-colors ${
                      marcada ? "bg-acento-suave" : "hover:bg-relleno/70"
                    }`}
                  >
                    <label className="flex min-w-[10rem] flex-1 cursor-pointer items-center gap-3">
                      <input
                        type="checkbox"
                        checked={marcada}
                        onChange={() => alternarColumna(nombre)}
                        className="size-4 shrink-0"
                      />
                      <span className="min-w-0 flex-1 truncate text-sm">
                        {nombre}
                      </span>
                    </label>

                    {marcada ? (
                      <select
                        value={origenActual}
                        onChange={(evento) => {
                          actualizarOrigen(nombre, evento.target.value);
                          const origen = configuracionDe(nombre).origen;
                          if (origen) {
                            confirmarSugerencia(claveCampo(origen.campo, origen.indice));
                          }
                        }}
                        aria-label={`Columna de origen para ${nombre}`}
                        className={`w-full shrink-0 rounded-(--radius-control) border px-2.5 py-1.5 text-[0.8125rem] sm:w-56 ${
                          origenActual
                            ? "border-borde bg-elevada"
                            : "border-alerta bg-alerta-suave text-alerta"
                        }`}
                      >
                        <option value="">Elegir columna del archivo devuelto…</option>
                        {/* La clave de los devueltos no es un dato que copiar. */}
                        {columnasDevueltas
                          .filter((origen) => origen !== estado.claveAportacion)
                          .map((origen) => (
                            <option key={origen} value={origen}>
                              {origen}
                            </option>
                          ))}
                      </select>
                    ) : (
                      !coincide && (
                        <span className="pie shrink-0">
                          sin coincidencia
                        </span>
                      )
                    )}
                    {marcada && (
                      <span className="basis-full empty:hidden">
                        <MarcaColumna
                          columna={configuracionDe(nombre).destino}
                          enUso={estado.configuracion}
                          onConfirmar={confirmarSugerencia}
                        />
                        <MarcaColumna
                          columna={configuracionDe(nombre).origen}
                          enUso={estado.configuracion}
                          valor={origenActual}
                          onConfirmar={confirmarSugerencia}
                        />
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </Tarjeta>

      {destinosAusentes.length > 0 && (
        <Alerta tono="aviso">
          La configuración actualizaba{" "}
          {destinosAusentes.length === 1 ? "una columna que no está" : "columnas que no están"} en
          este archivo base: {destinosAusentes.join(", ")}. Si siguen haciendo falta, márquelas
          arriba con su nombre actual.
        </Alerta>
      )}

      <Tarjeta titulo="Celdas vacías en los archivos devueltos">
        <div className="-my-3">
          <Interruptor
            etiqueta="Permitir que una celda vacía borre lo que ya había"
            ayuda="Desactivado, que es lo recomendable: si alguien no llenó su celda, no se borra el dato que ya estaba en el archivo base."
            activo={estado.permitirBorrado}
            onCambio={(valor) => despachar({ tipo: "permitirBorrado", valor })}
          />
        </div>
      </Tarjeta>
    </div>
  );
}
