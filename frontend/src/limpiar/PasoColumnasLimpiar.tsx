import { ArrowRight, Loader2, RotateCw, Trash2 } from "lucide-react";
import { useState } from "react";

import Alerta from "../componentes/Alerta";
import { CargarConfiguracion, GuardarConfiguracion, MarcaColumna } from "../componentes/Configuracion";
import ControlSegmentado from "../componentes/ControlSegmentado";
import Dialogo from "../componentes/Dialogo";
import Tarjeta from "../componentes/Tarjeta";
import {
  AVISO_DESCARTAR,
  type Accion,
  type EstadoLimpiar,
  MAX_COLUMNAS,
  construirConfiguracion,
  haceAlgo,
  nombreConfiguracion,
  peticion,
  previaVigente,
  resultadoSinDescargar,
} from "../estado/limpiar";
import { numero, plural } from "../servicios/formato";
import type {
  ColumnaLimpiable,
  ColumnaSolicitada,
  MayusculasLimpieza,
  OpcionesLimpieza,
  ResumenColumnaSalida,
} from "../tipos/limpieza";
import type { VistaPrevia } from "./useVistaPrevia";

interface Props {
  estado: EstadoLimpiar;
  despachar: (accion: Accion) => void;
  /** La vista previa la lleva el asistente: también decide su pista. */
  vistaPrevia: VistaPrevia;
  /** Ya pregunta antes de tirar un archivo limpio sin descargar. */
  onCargarConfiguracion: (archivo: File) => void;
  leyendoConfiguracion: boolean;
}

const MAYUSCULAS: { valor: MayusculasLimpieza; etiqueta: string }[] = [
  { valor: "sin_cambio", etiqueta: "Sin cambio" },
  { valor: "mayusculas", etiqueta: "MAYÚSCULAS" },
  { valor: "minusculas", etiqueta: "minúsculas" },
  { valor: "titulo", etiqueta: "Tipo Título" },
];

type CambioColumna =
  | { tipo: "marcar"; nombre: string; marcada: boolean }
  | { tipo: "opcion"; nombre: string; cambio: Partial<OpcionesLimpieza> };

export default function PasoColumnasLimpiar({
  estado,
  despachar,
  vistaPrevia,
  onCargarConfiguracion,
  leyendoConfiguracion,
}: Props) {
  const [aConfirmar, setAConfirmar] = useState<CambioColumna | null>(null);
  const { calculando, errorPrevia, reintentar } = vistaPrevia;

  if (!estado.archivo || !estado.columnas) {
    return (
      <p className="flex items-center gap-2 text-sm text-tenue">
        <Loader2 size={15} className="animate-spin" />
        Leyendo las columnas del archivo…
      </p>
    );
  }

  /** Con un archivo limpio sin descargar, cualquier cambio lo tira: se pregunta. */
  function cambiar(accion: CambioColumna) {
    if (resultadoSinDescargar(estado)) setAConfirmar(accion);
    else despachar(accion);
  }

  const vigente = previaVigente(estado);
  const porNombre = new Map(estado.previa?.columnas.map((c) => [c.nombre, c]) ?? []);
  const elegidas = new Map(estado.elegidas.map((c) => [c.nombre, c]));
  const llenas = estado.elegidas.length >= MAX_COLUMNAS;
  const aEnviar = peticion(estado);
  const limpiables = estado.columnas.filter((c) => c.limpiable).length;

  return (
    <div className="flex flex-col gap-5">
      <Dialogo
        abierto={aConfirmar !== null}
        destructivo
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo="¿Cambiar la limpieza?"
        textoConfirmar="Cambiar"
        onCancelar={() => setAConfirmar(null)}
        onConfirmar={() => {
          if (aConfirmar) despachar(aConfirmar);
          setAConfirmar(null);
        }}
      >
        {AVISO_DESCARTAR}
      </Dialogo>

      {estado.descartadas.length > 0 && (
        <Alerta
          tono="aviso"
          titulo={
            estado.descartadas.length === 1
              ? "Una columna de la configuración no se aplicó"
              : `${estado.descartadas.length} columnas de la configuración no se aplicaron`
          }
        >
          <ul className={estado.descartadas.length > 1 ? "mt-1 list-disc pl-5" : undefined}>
            {estado.descartadas.map((d) => (
              <li key={d.indice}>
                La configuración usaba «{d.guardada}»: {d.motivo}.
              </li>
            ))}
          </ul>
        </Alerta>
      )}

      {limpiables === 0 && (
        <Alerta tono="aviso" titulo="Este archivo no tiene columnas de texto">
          Sólo se limpian las columnas de texto; las de números o fechas no cambian con estas
          limpiezas.
        </Alerta>
      )}

      {errorPrevia && (
        <Alerta tono="error" titulo="No se pudo calcular qué cambiaría">
          <span className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
            <span>{errorPrevia}</span>
            <button
              type="button"
              onClick={reintentar}
              className="pulsable inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 font-medium text-acento hover:bg-relleno"
            >
              <RotateCw size={14} aria-hidden />
              Volver a intentarlo
            </button>
          </span>
        </Alerta>
      )}

      <Tarjeta
        titulo="Columnas"
        descripcion={
          estado.elegidas.length === 0
            ? "Marque las columnas que quiere limpiar. Cada una con sus propias opciones."
            : `${plural(estado.elegidas.length, "columna marcada", "columnas marcadas")}${
                llenas ? ` · como máximo ${MAX_COLUMNAS} a la vez` : ""
              }`
        }
        accion={<Total estado={estado} calculando={calculando} />}
        className="overflow-hidden"
      >
        <ul className="-mx-5 -my-5 divide-y divide-borde">
          {estado.columnas.map((columna) => (
            <FilaColumna
              key={columna.nombre}
              columna={columna}
              elegida={elegidas.get(columna.nombre)}
              resumen={vigente ? porNombre.get(columna.nombre) : undefined}
              calculando={calculando}
              bloqueada={llenas && !elegidas.has(columna.nombre)}
              estado={estado}
              despachar={despachar}
              cambiar={cambiar}
            />
          ))}
        </ul>
      </Tarjeta>

      {aEnviar.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <p className="pie mr-auto">¿Lo repetirá con otros archivos?</p>
          <GuardarConfiguracion
            nombreSugerido={nombreConfiguracion(estado)}
            construir={(nombre) => construirConfiguracion(estado, nombre)}
          />
        </div>
      )}
      <div className="-mt-3">
        <CargarConfiguracion onArchivo={onCargarConfiguracion} cargando={leyendoConfiguracion} />
      </div>
    </div>
  );
}

/** Lo que cambiaría en total, en la cabecera de la lista. */
function Total({ estado, calculando }: { estado: EstadoLimpiar; calculando: boolean }) {
  if (peticion(estado).length === 0) return null;
  if (!previaVigente(estado) || !estado.previa) {
    return calculando ? (
      <p className="pie flex items-center gap-1.5">
        <Loader2 size={13} className="animate-spin" aria-hidden />
        Calculando…
      </p>
    ) : null;
  }
  const total = estado.previa.total_cambian;
  return (
    <p className={`text-sm font-semibold ${total === 0 ? "text-tenue" : "text-tinta"}`}>
      {total === 0 ? "No cambia nada" : `Cambian ${plural(total, "celda", "celdas")}`}
    </p>
  );
}

function FilaColumna({
  columna,
  elegida,
  resumen,
  calculando,
  bloqueada,
  estado,
  despachar,
  cambiar,
}: {
  columna: ColumnaLimpiable;
  elegida: ColumnaSolicitada | undefined;
  resumen: ResumenColumnaSalida | undefined;
  calculando: boolean;
  bloqueada: boolean;
  estado: EstadoLimpiar;
  despachar: (accion: Accion) => void;
  cambiar: (accion: CambioColumna) => void;
}) {
  const { nombre } = columna;
  const desactivada = !columna.limpiable || bloqueada;
  const sugerida = estado.configuracion?.columnas.find(
    (c) => c.estado === "sugerida" && c.columna === nombre,
  );
  const opcion = (cambio: Partial<OpcionesLimpieza>) => cambiar({ tipo: "opcion", nombre, cambio });

  return (
    <li className={elegida ? "bg-acento-suave/35" : undefined}>
      <label
        className={`flex min-h-12 items-center gap-3 px-5 py-2.5 ${
          desactivada ? "cursor-not-allowed" : "cursor-pointer"
        }`}
      >
        <input
          type="checkbox"
          checked={Boolean(elegida)}
          disabled={desactivada}
          onChange={(evento) => cambiar({ tipo: "marcar", nombre, marcada: evento.target.checked })}
        />
        <span
          className={`min-w-0 flex-1 truncate text-sm ${
            columna.limpiable ? "font-medium" : "text-tenue"
          }`}
          title={nombre}
        >
          {nombre}
        </span>
        {/* El motivo, dentro de la etiqueta: lo ve todo el mundo y el lector de
            pantalla lo lee con la casilla (un «title» no llega a ninguno de los dos). */}
        {!columna.limpiable ? (
          <span className="pie shrink-0">No se puede limpiar: {columna.motivo ?? "no es texto"}</span>
        ) : (
          bloqueada && (
            <span className="pie shrink-0">
              Máximo {MAX_COLUMNAS} a la vez: desmarque otra
            </span>
          )
        )}
      </label>

      {sugerida && (
        <div className="-mt-1 px-5 pb-2 pl-12">
          <MarcaColumna
            columna={sugerida}
            enUso={estado.configuracion}
            onConfirmar={(clave) => despachar({ tipo: "confirmarSugerencia", clave })}
          />
        </div>
      )}

      {elegida && (
        <div className="desplegar grid gap-x-8 gap-y-4 px-5 pt-1 pb-5 pl-12 lg:grid-cols-2">
          <fieldset className="flex min-w-0 flex-col gap-3">
            <legend className="sr-only">Limpieza de {nombre}</legend>
            <Casilla
              etiqueta="Quitar espacios de más"
              ayuda="Al principio, al final y repetidos; también los espacios duros pegados de una web."
              marcada={elegida.espacios}
              onCambio={(valor) => opcion({ espacios: valor })}
            />
            <div>
              <p className="mb-1.5 text-sm font-medium">Mayúsculas</p>
              <ControlSegmentado
                etiqueta={`Mayúsculas de ${nombre}`}
                opciones={MAYUSCULAS}
                valor={elegida.mayusculas}
                onCambio={(valor) => opcion({ mayusculas: valor })}
              />
              {elegida.mayusculas === "titulo" && (
                <p className="pie mt-1.5">
                  «JUAN DE LA CRUZ» queda «Juan de la Cruz»: de, del, la, las, los, y, e van en
                  minúscula salvo al principio.
                </p>
              )}
            </div>
            <Casilla
              etiqueta="Quitar acentos"
              ayuda="Á queda A, é queda e, ü queda u."
              marcada={elegida.quitar_acentos}
              onCambio={(valor) => opcion({ quitar_acentos: valor })}
            />
            {elegida.quitar_acentos && (
              <div className="desplegar pl-7">
                <Casilla
                  etiqueta="Conservar la Ñ"
                  ayuda="Sin marcar, la ñ también se cambia por n."
                  marcada={elegida.conservar_enie}
                  onCambio={(valor) => opcion({ conservar_enie: valor })}
                />
              </div>
            )}
          </fieldset>

          <div className="min-w-0" aria-live="polite">
            {!haceAlgo(elegida) ? (
              <p className="pie text-alerta">
                Elija al menos una limpieza o desmarque la columna.
              </p>
            ) : resumen ? (
              <ResumenColumna resumen={resumen} />
            ) : calculando ? (
              <p className="pie flex items-center gap-1.5">
                <Loader2 size={13} className="animate-spin" aria-hidden />
                Calculando qué cambia…
              </p>
            ) : null}
          </div>
        </div>
      )}
    </li>
  );
}

function ResumenColumna({ resumen }: { resumen: ResumenColumnaSalida }) {
  if (resumen.cambian === 0) {
    return (
      <p className="text-sm font-medium text-tenue">
        No cambia nada: esta columna ya está así.
      </p>
    );
  }
  return (
    <div>
      <p className="text-sm font-semibold">
        Cambian {plural(resumen.cambian, "celda", "celdas")}
        {resumen.quedan_vacias > 0 && (
          <span className="font-normal text-tenue">
            {" "}
            · {numero(resumen.quedan_vacias)}{" "}
            {resumen.quedan_vacias === 1 ? "queda vacía" : "quedan vacías"}
          </span>
        )}
      </p>
      <p className="pie mt-2">Por ejemplo:</p>
      <ul className="mt-1 flex flex-col gap-1.5">
        {resumen.ejemplos.map((ejemplo, indice) => (
          <li
            key={`${ejemplo.antes}-${indice}`}
            className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[0.8125rem]"
          >
            <Valor texto={ejemplo.antes} tachado />
            <ArrowRight size={13} aria-label="queda" className="shrink-0 text-tenue" />
            <Valor texto={ejemplo.despues} />
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Un valor de ejemplo con sus espacios a la vista: en «antes», los espacios
 *  de más son justo lo que se quita. Un texto vacío no es lo mismo que una
 *  celda vacía: en un .xlsx, una celda de sólo espacios llega así. */
function Valor({ texto, tachado = false }: { texto: string | null; tachado?: boolean }) {
  if (texto === null || texto === "") {
    return (
      <span className="rounded-md bg-relleno px-1.5 py-0.5 text-tenue italic">
        {texto === null ? "(vacía)" : "(en blanco)"}
      </span>
    );
  }
  return (
    <span
      className={`max-w-full rounded-md px-1.5 py-0.5 break-words whitespace-pre-wrap ${
        tachado ? "bg-relleno text-tenue" : "bg-elevada font-medium text-tinta ring-1 ring-borde"
      }`}
    >
      {texto}
    </span>
  );
}

function Casilla({
  etiqueta,
  ayuda,
  marcada,
  onCambio,
}: {
  etiqueta: string;
  ayuda: string;
  marcada: boolean;
  onCambio: (valor: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3">
      <input
        type="checkbox"
        checked={marcada}
        onChange={(evento) => onCambio(evento.target.checked)}
        className="mt-0.5"
      />
      <span className="min-w-0">
        <span className="block text-sm font-medium">{etiqueta}</span>
        <span className="pie block">{ayuda}</span>
      </span>
    </label>
  );
}
