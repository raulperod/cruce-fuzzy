import { Check, Search, Undo2, Unlink, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import { ErrorApi, api } from "../servicios/api";
import type {
  CandidatoSalida,
  Decision,
  DetalleFilaPrevia,
  RespuestaCandidatos,
} from "../tipos/api";
import Alerta from "./Alerta";
import Boton from "./Boton";
import Etiqueta from "./Etiqueta";
import { REVISIONES } from "./TablaVistaPrevia";

interface Props {
  sesion: string;
  tarea: string;
  /** La fila que se revisa. Nulo: cerrado. */
  detalle: DetalleFilaPrevia | null;
  /** Por dónde va, p. ej. «Fila 3 de 40». */
  avance: string;
  columnasA: string[];
  columnasB: string[];
  /** Las columnas que se compararon, para nombrarlas. */
  comparadas: { a: string; b: string };
  exactas?: { a: string; b: string };
  /** Uno a uno: una fila de B que ya tiene pareja no se puede elegir. */
  unoAUno: boolean;
  decisiones: Decision[];
  /** Aplica la decisión (nulo: deshacer) y devuelve el motivo si no se pudo. */
  onDecidir: (decision: Decision | null) => Promise<string | null>;
  onSaltar: () => void;
  onCerrar: () => void;
}

const ESPERA_BUSQUEDA_MS = 300;

/** Para decidir la pareja de una fila del cruce.
 *
 *  Es un `<dialog>` propio y no `Dialogo`: aquél se reserva para confirmar lo que no
 *  tiene vuelta atrás, y aquí todo se puede deshacer. */
export default function PanelRevision(props: Props) {
  const { detalle, onCerrar } = props;
  const dialogo = useRef<HTMLDialogElement>(null);
  const idTitulo = useId();
  const abierto = detalle !== null;

  useEffect(() => {
    const elemento = dialogo.current;
    if (!elemento) return;
    if (abierto && !elemento.open) elemento.showModal();
    if (!abierto && elemento.open) elemento.close();
  }, [abierto]);

  return (
    <dialog
      ref={dialogo}
      aria-labelledby={idTitulo}
      onCancel={(evento) => {
        // Se cierra desde el estado, no desde el navegador, para que no se desincronicen.
        evento.preventDefault();
        onCerrar();
      }}
      onClick={(evento) => {
        if (evento.target === dialogo.current) onCerrar();
      }}
      className="dialogo m-auto max-h-[calc(100dvh-1.5rem)] w-[min(44rem,calc(100vw-1.5rem))] overflow-y-auto rounded-2xl bg-elevada p-0 text-tinta shadow-[0_0_0_0.5px_rgb(0_0_0/0.1),0_24px_60px_rgb(0_0_0/0.28)]"
    >
      {/* Otra fila, otro contenido: la búsqueda y los avisos de la anterior no se arrastran. */}
      {detalle && (
        <Contenido key={detalle.indice_a} {...props} detalle={detalle} idTitulo={idTitulo} />
      )}
    </dialog>
  );
}

function Contenido({
  sesion,
  tarea,
  detalle,
  avance,
  columnasA,
  columnasB,
  comparadas,
  exactas,
  unoAUno,
  decisiones,
  onDecidir,
  onSaltar,
  onCerrar,
  idTitulo,
}: Props & { detalle: DetalleFilaPrevia; idTitulo: string }) {
  const [datos, setDatos] = useState<RespuestaCandidatos | null>(null);
  const [escrito, setEscrito] = useState("");
  const [busqueda, setBusqueda] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [aplicando, setAplicando] = useState(false);
  const titulo = useRef<HTMLHeadingElement>(null);
  const indiceA = detalle.indice_a;

  // Al pasar de fila desaparece el botón que tenía el foco: sin esto se perdería.
  useEffect(() => titulo.current?.focus(), []);

  useEffect(() => {
    const texto = escrito.trim();
    const espera = setTimeout(
      () => setBusqueda(texto.length >= 2 ? texto : null),
      ESPERA_BUSQUEDA_MS,
    );
    return () => clearTimeout(espera);
  }, [escrito]);

  useEffect(() => {
    let vigente = true;
    api
      .candidatos(sesion, tarea, {
        indice_a: indiceA,
        busqueda,
        columnas_a: columnasA,
        columnas_b: columnasB,
        decisiones,
      })
      .then((respuesta) => {
        if (vigente) setDatos(respuesta);
      })
      .catch((fallo: unknown) => {
        if (vigente) {
          setError(
            fallo instanceof ErrorApi ? fallo.message : "No se pudieron buscar las parejas.",
          );
        }
      });
    return () => {
      vigente = false;
    };
  }, [sesion, tarea, indiceA, busqueda, columnasA, columnasB, decisiones]);

  async function decidir(decision: Decision | null) {
    setAplicando(true);
    setError(null);
    const motivo = await onDecidir(decision);
    setAplicando(false);
    if (motivo) setError(motivo);
  }

  const revision = detalle.revision ? REVISIONES[detalle.revision] : undefined;
  const ocupado = aplicando || !datos;

  return (
    <div className="flex flex-col gap-4 p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="pie">{avance}</p>
          <h2
            id={idTitulo}
            ref={titulo}
            tabIndex={-1}
            className="text-[1.0625rem] leading-snug font-semibold break-words outline-none"
          >
            {datos ? datos.valor_a || "Sin valor" : "Buscando…"}
          </h2>
          <p className="pie mt-0.5">{comparadas.a}, del Archivo A</p>
        </div>
        <button
          type="button"
          onClick={onCerrar}
          aria-label="Cerrar"
          className="pulsable shrink-0 rounded-full bg-relleno p-1.5 text-tenue hover:bg-borde"
        >
          <X size={16} aria-hidden />
        </button>
      </div>

      {datos && (
        <Celdas
          columnas={columnasA}
          celdas={datos.celdas_a}
          omitir={comparadas.a}
          exacta={exactas && { columna: exactas.a, valor: datos.exacto_a }}
        />
      )}

      {/* Siempre en el DOM, para que el lector de pantalla anuncie el motivo. */}
      <div role="alert" className="empty:hidden">
        {error && (
          <Alerta tono="error" anunciar={false}>
            {error}
          </Alerta>
        )}
      </div>

      {datos && (
        <section className="flex flex-col gap-2">
          <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold">
            Pareja actual
            {revision && <Etiqueta tono={revision.tono}>{revision.texto}</Etiqueta>}
          </h3>
          {datos.actual ? (
            <Candidato
              candidato={datos.actual}
              columnas={columnasB}
              comparada={comparadas.b}
              exacta={exactas?.b}
            />
          ) : (
            <p className="pie">No tiene pareja en el Archivo B.</p>
          )}
          <div className="flex flex-wrap gap-2">
            {detalle.revision ? (
              <Boton
                tono="secundario"
                icono={<Undo2 size={15} />}
                disabled={ocupado}
                onClick={() => void decidir(null)}
              >
                Deshacer
              </Boton>
            ) : (
              <>
                <Boton
                  icono={<Check size={15} />}
                  disabled={ocupado}
                  onClick={() =>
                    void decidir({ indice_a: indiceA, accion: "confirmar", indice_b: null })
                  }
                >
                  {datos.actual ? "Es correcta" : "Es correcto que no tenga pareja"}
                </Boton>
                {datos.actual && (
                  <Boton
                    tono="secundario"
                    icono={<Unlink size={15} />}
                    disabled={ocupado}
                    onClick={() =>
                      void decidir({ indice_a: indiceA, accion: "quitar", indice_b: null })
                    }
                  >
                    Dejar sin pareja
                  </Boton>
                )}
              </>
            )}
            <Boton tono="sutil" disabled={aplicando} onClick={onSaltar}>
              Siguiente sin revisar
            </Boton>
          </div>
        </section>
      )}

      <section className="flex flex-col gap-2 border-t border-borde pt-4">
        <h3 className="text-sm font-semibold">
          {busqueda ? "Lo que coincide con la búsqueda" : "Lo más parecido en el Archivo B"}
        </h3>
        <label className="flex items-center gap-2 rounded-(--radius-control) border border-borde bg-elevada px-3 py-2 text-sm">
          <Search size={15} aria-hidden className="shrink-0 text-tenue" />
          <span className="sr-only">Buscar en el Archivo B por {comparadas.b}</span>
          <input
            type="search"
            value={escrito}
            maxLength={200}
            onChange={(evento) => setEscrito(evento.target.value)}
            placeholder={`Buscar por ${comparadas.b}`}
            className="w-full min-w-0 bg-transparent outline-none"
          />
        </label>
        {datos && (
          <p role="status" className="pie">
            {datos.candidatos.length === 0
              ? busqueda
                ? "Ninguna otra fila contiene esas palabras."
                : "No hay otras filas parecidas."
              : datos.hay_mas && busqueda
                ? `Se muestran las ${datos.candidatos.length} más parecidas; escriba más para acotar.`
                : null}
          </p>
        )}
        <ul className="flex flex-col gap-2">
          {datos?.candidatos.map((candidato) => (
            <li key={candidato.indice_b}>
              <Candidato
                candidato={candidato}
                columnas={columnasB}
                comparada={comparadas.b}
                exacta={exactas?.b}
                impedido={unoAUno && candidato.usada_por !== null}
                desactivado={ocupado}
                onUsar={() =>
                  void decidir({
                    indice_a: indiceA,
                    accion: "usar",
                    indice_b: candidato.indice_b,
                  })
                }
              />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

const SITUACIONES = {
  igual: { texto: "mismo dato", tono: "exito" },
  distinto: { texto: "otro dato", tono: "alerta" },
  sin_dato: { texto: "sin dato", tono: "alerta" },
} as const;

function Candidato({
  candidato,
  columnas,
  comparada,
  exacta,
  impedido = false,
  desactivado = false,
  onUsar,
}: {
  candidato: CandidatoSalida;
  columnas: string[];
  comparada: string;
  exacta?: string;
  /** En uno a uno, ya es la pareja de otra. */
  impedido?: boolean;
  desactivado?: boolean;
  onUsar?: () => void;
}) {
  const situacion = candidato.situacion_exacta && SITUACIONES[candidato.situacion_exacta];
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-borde px-3 py-2.5">
      <div className="min-w-0 flex-1 basis-56">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <span className="font-medium break-words">{candidato.valor || "Sin valor"}</span>
          <Etiqueta tono="neutro" titulo="Parecido, de 0 a 100">
            {candidato.puntuacion}
          </Etiqueta>
          {exacta && situacion && (
            <Etiqueta tono={situacion.tono}>
              {exacta}: {situacion.texto}
            </Etiqueta>
          )}
        </p>
        <Celdas
          columnas={columnas}
          celdas={candidato.celdas}
          omitir={comparada}
          exacta={exacta ? { columna: exacta, valor: candidato.exacto } : undefined}
        />
        {candidato.usada_por !== null && (
          <p className="pie mt-1 text-alerta">
            Ya es la pareja de «{candidato.usada_por}»
            {impedido && ". Para usarla aquí, quítesela antes a esa fila"}.
          </p>
        )}
      </div>
      {onUsar && (
        <Boton tono="secundario" disabled={desactivado || impedido} onClick={onUsar}>
          Usar ésta
          <span className="sr-only">: {candidato.valor}</span>
        </Boton>
      )}
    </div>
  );
}

/** Las demás columnas de una fila, en una línea; la exacta primero, aunque no se eligiera
 *  para el archivo, porque es la que distingue a dos homónimos. */
function Celdas({
  columnas,
  celdas,
  omitir,
  exacta,
}: {
  columnas: string[];
  celdas: (string | null)[];
  omitir: string;
  exacta?: { columna: string; valor: string | null };
}) {
  const pares = columnas
    .map((columna, indice) => ({ columna, valor: celdas[indice] }))
    .filter(({ columna }) => columna !== omitir && columna !== exacta?.columna);
  if (exacta) pares.unshift(exacta);
  if (!pares.length) return null;
  return (
    <p className="pie mt-0.5 line-clamp-3 break-words">
      {pares.map(({ columna, valor }, indice) => (
        <span key={columna}>
          {indice > 0 && " · "}
          {columna}: <span className="text-tinta">{valor || "—"}</span>
        </span>
      ))}
    </p>
  );
}
