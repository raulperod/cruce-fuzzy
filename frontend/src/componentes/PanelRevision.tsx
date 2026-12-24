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
import Parecidos from "./Parecidos";
import { REVISIONES } from "./TablaVistaPrevia";
import { useClicFuera } from "./useClicFuera";

interface Props {
  sesion: string;
  tarea: string;
  /** La fila que se revisa. Nulo: cerrado. */
  detalle: DetalleFilaPrevia | null;
  /** Por dónde va, p. ej. «Fila 3 de 40». */
  avance: string;
  columnasA: string[];
  columnasB: string[];
  /** Las columnas del dato principal, para nombrarlas. */
  comparadas: { a: string; b: string };
  /** Cómo se llama cada dato comparado, y dónde se busca en B. */
  nombresDatos: string[];
  buscarPor: string;
  exactas?: { a: string; b: string };
  /** Se abrió desde otra fila, a la que se vuelve al acabar. */
  vieneDeOtra: boolean;
  /** Ya se está buscando la siguiente: de ésta no se pide ni se decide nada más. */
  pasando: boolean;
  decisiones: Decision[];
  /** Aplica la decisión (nulo: deshacer) y devuelve el motivo si no se pudo. */
  onDecidir: (decision: Decision | null) => Promise<string | null>;
  /** Pasa a la fila de A que tiene ocupada una de B; devuelve el motivo si no se pudo. */
  onRevisarOtra: (fila: number) => Promise<string | null>;
  onSaltar: () => void;
  onCerrar: () => void;
}

const ESPERA_BUSQUEDA_MS = 300;
// Cuántas filas de B se piden, y cuántas más con «Ver más». El tope es el del servidor.
const PARECIDAS = 5;
const BUSCADAS = 20;
const MAXIMO = 1000;

/** Para decidir la pareja de una fila del cruce.
 *
 *  Es un `<dialog>` propio y no `Dialogo`: aquél se reserva para confirmar lo que no
 *  tiene vuelta atrás, y aquí todo se puede deshacer. */
export default function PanelRevision(props: Props) {
  const { detalle, onCerrar } = props;
  // Mientras se guarda una decisión no se cierra: con otra fila abierta antes de la
  // respuesta, la segunda decisión borraría la primera.
  const [aplicando, setAplicando] = useState(false);
  const cerrar = () => {
    if (!aplicando) onCerrar();
  };
  const clicFuera = useClicFuera(cerrar);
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
        cerrar();
      }}
      {...clicFuera}
      className="dialogo m-auto max-h-[calc(100dvh-1.5rem)] w-[min(44rem,calc(100vw-1.5rem))] overflow-y-auto rounded-2xl bg-elevada p-0 text-tinta shadow-[0_0_0_0.5px_rgb(0_0_0/0.1),0_24px_60px_rgb(0_0_0/0.28)]"
    >
      {/* Otra fila, otro contenido: la búsqueda y los avisos de la anterior no se arrastran. */}
      {detalle && (
        <Contenido
          key={detalle.indice_a}
          {...props}
          detalle={detalle}
          idTitulo={idTitulo}
          aplicando={aplicando}
          onAplicando={setAplicando}
        />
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
  nombresDatos,
  buscarPor,
  exactas,
  vieneDeOtra,
  pasando,
  decisiones,
  onDecidir,
  onRevisarOtra,
  onSaltar,
  onCerrar,
  idTitulo,
  aplicando,
  onAplicando,
}: Props & {
  detalle: DetalleFilaPrevia;
  idTitulo: string;
  aplicando: boolean;
  onAplicando: (aplicando: boolean) => void;
}) {
  const [datos, setDatos] = useState<RespuestaCandidatos | null>(null);
  const [escrito, setEscrito] = useState("");
  const [busqueda, setBusqueda] = useState<string | null>(null);
  const [mas, setMas] = useState(0);
  // Aparte: que una búsqueda salga bien no borra por qué se rechazó una decisión.
  const [errorBusqueda, setErrorBusqueda] = useState<string | null>(null);
  const [errorDecision, setErrorDecision] = useState<string | null>(null);
  const error = errorDecision ?? errorBusqueda;
  const titulo = useRef<HTMLHeadingElement>(null);
  const indiceA = detalle.indice_a;

  // Al pasar de fila desaparece el botón que tenía el foco: sin esto se perdería.
  useEffect(() => titulo.current?.focus(), []);

  useEffect(() => {
    const texto = escrito.trim();
    const espera = setTimeout(
      () => {
        setBusqueda(texto.length >= 2 ? texto : null);
        setMas(0);
      },
      ESPERA_BUSQUEDA_MS,
    );
    return () => clearTimeout(espera);
  }, [escrito]);

  useEffect(() => {
    if (pasando) return;
    let vigente = true;
    api
      .candidatos(sesion, tarea, {
        indice_a: indiceA,
        busqueda,
        limite: Math.min((busqueda ? BUSCADAS : PARECIDAS) + mas, MAXIMO),
        columnas_a: columnasA,
        columnas_b: columnasB,
        decisiones,
      })
      .then((respuesta) => {
        if (!vigente) return;
        setDatos(respuesta);
        setErrorBusqueda(null);
      })
      .catch((fallo: unknown) => {
        if (vigente) {
          setErrorBusqueda(
            fallo instanceof ErrorApi ? fallo.message : "No se pudieron buscar las parejas.",
          );
        }
      });
    return () => {
      vigente = false;
    };
  }, [sesion, tarea, indiceA, busqueda, mas, columnasA, columnasB, decisiones, pasando]);

  async function esperando(hacer: () => Promise<string | null>) {
    onAplicando(true);
    setErrorDecision(null);
    const motivo = await hacer();
    onAplicando(false);
    setErrorDecision(motivo);
    // El botón que se usó puede haber desaparecido («Deshacer»): el foco, al título.
    titulo.current?.focus();
  }
  const decidir = (decision: Decision | null) => esperando(() => onDecidir(decision));

  const revision = detalle.revision ? REVISIONES[detalle.revision] : undefined;
  const ocupado = aplicando || pasando || !datos;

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
          disabled={aplicando}
          aria-label="Cerrar"
          className="pulsable shrink-0 rounded-full bg-relleno p-1.5 text-tenue hover:bg-borde disabled:cursor-not-allowed disabled:opacity-50"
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
              nombresDatos={nombresDatos}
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
            <Boton tono="sutil" disabled={aplicando || pasando} onClick={onSaltar}>
              {vieneDeOtra ? "Volver a la otra fila" : "Siguiente sin revisar"}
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
          <span className="sr-only">Buscar en el Archivo B por {buscarPor}</span>
          <input
            type="search"
            value={escrito}
            maxLength={200}
            onChange={(evento) => setEscrito(evento.target.value)}
            placeholder={`Buscar por ${buscarPor}`}
            className="w-full min-w-0 bg-transparent outline-none"
          />
        </label>
        {datos && (
          <p role="status" className="pie">
            {datos.candidatos.length === 0
              ? busqueda
                ? "Ninguna otra fila contiene esas palabras."
                : "No hay otras filas parecidas."
              : datos.hay_mas
                ? `Se muestran las ${datos.candidatos.length} más parecidas.`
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
                nombresDatos={nombresDatos}
                exacta={exactas?.b}
                impedido={datos.uno_a_uno && candidato.usada_por_fila !== null}
                desactivado={ocupado}
                onRevisarOtra={
                  // Una sola vuelta: desde la otra no se salta a una tercera.
                  vieneDeOtra ? undefined : (fila) => void esperando(() => onRevisarOtra(fila))
                }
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
        {datos?.hay_mas && datos.candidatos.length < MAXIMO && (
          <button
            type="button"
            onClick={() => setMas((antes) => antes + BUSCADAS)}
            className="pulsable self-start rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
          >
            Ver más
          </button>
        )}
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
  nombresDatos,
  exacta,
  impedido = false,
  desactivado = false,
  onUsar,
  onRevisarOtra,
}: {
  candidato: CandidatoSalida;
  columnas: string[];
  comparada: string;
  nombresDatos: string[];
  exacta?: string;
  /** En uno a uno, ya es la pareja de otra. */
  impedido?: boolean;
  desactivado?: boolean;
  onUsar?: () => void;
  onRevisarOtra?: (fila: number) => void;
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
        {candidato.parecidos && (
          <Parecidos nombres={nombresDatos} valores={candidato.parecidos} />
        )}
        <Celdas
          columnas={columnas}
          celdas={candidato.celdas}
          omitir={comparada}
          exacta={exacta ? { columna: exacta, valor: candidato.exacto } : undefined}
        />
        {candidato.usada_por_fila !== null && (
          <p className="pie mt-1 text-alerta">
            Ya es la pareja de{" "}
            {candidato.usada_por ? `«${candidato.usada_por}»` : "una fila sin valor"}
            {impedido && ". Para usarla aquí, quítesela antes a esa fila"}.
            {impedido && onRevisarOtra && (
              <button
                type="button"
                disabled={desactivado}
                onClick={() => onRevisarOtra(candidato.usada_por_fila!)}
                className="pulsable ml-1 rounded-md px-1.5 py-0.5 font-medium text-acento hover:bg-relleno disabled:text-tenue"
              >
                Revisar esa fila
              </button>
            )}
          </p>
        )}
      </div>
      {onUsar && (
        <Boton tono="secundario" disabled={desactivado || impedido} onClick={onUsar}>
          Usar ésta
          {/* La fila distingue a dos homónimos en un lector de pantalla. */}
          <span className="sr-only">
            : {candidato.valor}, fila {candidato.indice_b + 1} de B
          </span>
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
