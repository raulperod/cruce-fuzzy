import { Check, Undo2, Users, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import Etiqueta from "../componentes/Etiqueta";
import { useClicFuera } from "../componentes/useClicFuera";
import { useVistaPorPartes } from "../componentes/useVistaPorPartes";
import { ErrorApi } from "../servicios/api";
import { numero, plural } from "../servicios/formato";
import type { DecisionGrupo, VistaPreviaDuplicados } from "../tipos/duplicados";

interface Props {
  /** El grupo que se revisa, por su número. Nulo: cerrado. */
  grupo: number | null;
  /** Lo ya decidido sobre él. */
  decision: DecisionGrupo | undefined;
  /** Sus filas, por páginas. */
  pedir: (
    grupo: number,
    desplazamiento: number,
    limite: number,
  ) => Promise<VistaPreviaDuplicados>;
  /** Aplica la decisión (nulo: deshacer) y devuelve el motivo si no se pudo. */
  onDecidir: (grupo: number, decision: DecisionGrupo | null) => Promise<string | null>;
  onIr: (grupo: number) => void;
  onCerrar: () => void;
}

/** Las más que se pueden ver y elegir de un grupo: el tope del servidor. */
const MAXIMO = 1000;
// Delante de las columnas del archivo van las del resultado: GRUPO, PARECIDO, REVISAR y
// FILA_ORIGINAL (con otro nombre si chocan, pero en ese orden).
const PARECIDO = 1;
const REVISAR = 2;
const FILA_ORIGINAL = 3;
const ANADIDAS = 4;

/** Para decidir qué filas de un grupo se conservan. */
export default function PanelGrupo(props: Props) {
  const { grupo, onCerrar } = props;
  // Mientras se guarda no se cierra: otra decisión antes de la respuesta borraría ésta.
  const [aplicando, setAplicando] = useState(false);
  const cerrar = () => {
    if (!aplicando) onCerrar();
  };
  const clicFuera = useClicFuera(cerrar);
  const dialogo = useRef<HTMLDialogElement>(null);
  const idTitulo = useId();
  const abierto = grupo !== null;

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
      className="dialogo m-auto max-h-[calc(100dvh-1.5rem)] w-[min(60rem,calc(100vw-1.5rem))] overflow-y-auto rounded-2xl bg-elevada p-0 text-tinta shadow-[0_0_0_0.5px_rgb(0_0_0/0.1),0_24px_60px_rgb(0_0_0/0.28)]"
    >
      {/* Otro grupo, otro contenido: lo marcado en el anterior no se arrastra. */}
      {grupo !== null && (
        <Contenido
          key={grupo}
          {...props}
          grupo={grupo}
          idTitulo={idTitulo}
          aplicando={aplicando}
          onAplicando={setAplicando}
        />
      )}
    </dialog>
  );
}

function Contenido({
  grupo,
  decision,
  pedir,
  onDecidir,
  onIr,
  onCerrar,
  idTitulo,
  aplicando,
  onAplicando,
}: Props & {
  grupo: number;
  idTitulo: string;
  aplicando: boolean;
  onAplicando: (aplicando: boolean) => void;
}) {
  // Lo que marcó la persona; nulo mientras valga lo propuesto por la regla.
  const [marcadas, setMarcadas] = useState<ReadonlySet<number> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);

  const vista = useVistaPorPartes<VistaPreviaDuplicados>(
    String(grupo),
    (desplazamiento, limite) => pedir(grupo, desplazamiento, limite),
    (fallo) =>
      setError(fallo instanceof ErrorApi ? fallo.message : "No se pudieron leer las filas."),
    { maximo: MAXIMO },
  );
  const datos = vista.datos;
  const propuesta = datos?.propuesta ?? null;
  const elegidas = marcadas ?? new Set(propuesta === null ? [] : [propuesta]);
  const seConserva = (fila: number) =>
    decision ? decision.todas || decision.conservar.includes(fila) : elegidas.has(fila);

  function marcar(fila: number, si: boolean) {
    const nuevas = new Set(elegidas);
    if (si) nuevas.add(fila);
    else nuevas.delete(fila);
    setMarcadas(nuevas);
  }

  async function decidir(nueva: DecisionGrupo | null) {
    onAplicando(true);
    setError(null);
    const motivo = await onDecidir(grupo, nueva);
    onAplicando(false);
    setError(motivo);
    if (!nueva && !motivo) setMarcadas(null);
    // El botón que se usó puede haber desaparecido («Deshacer»): el foco, al título.
    titulo.current?.focus();
  }

  const total = datos?.total ?? 0;
  const porRevisar = Boolean(datos?.filas[0]?.[REVISAR]);
  const ocupado = aplicando || !datos;
  const sinVer = total - (datos?.filas.length ?? 0);
  // Contra la que propone la regla o, si aún no se ha cargado, contra la primera.
  const referencia =
    datos?.filas[Math.max(datos.detalles.findIndex((d) => d.fila === propuesta), 0)];

  return (
    <div className="flex flex-col gap-4 p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2
            id={idTitulo}
            ref={titulo}
            tabIndex={-1}
            className="flex flex-wrap items-center gap-2 text-[1.0625rem] leading-snug font-semibold outline-none"
          >
            Grupo {numero(grupo)}
            {datos && ` · ${plural(total, "fila", "filas")}`}
            {decision && (
              <Etiqueta tono="acento">
                {decision.todas ? "No son duplicados" : "Decidido a mano"}
              </Etiqueta>
            )}
          </h2>
          <p className="pie mt-0.5">
            {decision
              ? "Para cambiarlo, primero deshaga la decisión."
              : porRevisar
                ? "Puede juntar a personas distintas: hasta que decida, se conservan todas sus filas. Está marcada la que propone la regla."
                : "Marque las filas que quiere conservar. Está marcada la que propone la regla."}
          </p>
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

      {/* Siempre en el DOM, para que el lector de pantalla anuncie el motivo. */}
      <div role="alert" className="empty:hidden">
        {error && (
          <Alerta tono="error" anunciar={false}>
            {error}
          </Alerta>
        )}
      </div>

      {datos && referencia && (
        <div className="relative overflow-x-auto rounded-xl border border-borde">
          <table className="w-full border-collapse text-left text-[0.8125rem]">
            <thead>
              <tr className="text-xs text-tenue">
                {["Conservar", "Fila", "Parecido", ...datos.columnas.slice(ANADIDAS)].map(
                  (nombre, indice) => (
                    <th
                      key={indice}
                      scope="col"
                      className="border-b border-borde bg-fondo/60 px-3 py-2 font-semibold whitespace-nowrap"
                    >
                      {nombre}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {datos.filas.map((celdas, indice) => {
                const { fila } = datos.detalles[indice];
                const conserva = seConserva(fila);
                return (
                  <tr key={fila} className="border-b border-borde last:border-0">
                    <td className="px-3 py-2">
                      <input
                        type="checkbox"
                        checked={conserva}
                        disabled={ocupado || decision !== undefined}
                        onChange={(evento) => marcar(fila, evento.target.checked)}
                        aria-label={`Conservar la fila ${celdas[FILA_ORIGINAL]}`}
                        className="size-4"
                      />
                    </td>
                    <td className="px-3 py-2 tabular-nums">{celdas[FILA_ORIGINAL]}</td>
                    <td className="px-3 py-2 tabular-nums">{celdas[PARECIDO]}</td>
                    {celdas.slice(ANADIDAS).map((valor, columna) => {
                      const distinta =
                        (valor ?? "") !== (referencia[columna + ANADIDAS] ?? "");
                      return (
                        <td
                          key={columna}
                          title={valor ?? ""}
                          className={`max-w-[18rem] truncate px-3 py-2 ${distinta ? "bg-alerta-suave font-medium" : ""}`}
                        >
                          {valor || (
                            <span className="text-tenue">
                              <span aria-hidden>—</span>
                              <span className="sr-only">vacía</span>
                            </span>
                          )}
                          {distinta && <span className="sr-only"> (distinta)</span>}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {!decision && propuesta !== null && datos && !datos.detalles.some((d) => d.fila === propuesta) && (
        <p className="text-sm">
          {/* La fila 1 de Excel es la cabecera. */}
          La regla propone la fila {numero(datos.fila_propuesta ?? 0)}, que está más abajo
          {elegidas.has(propuesta) ? " y está marcada" : ""}.{" "}
          <button
            type="button"
            onClick={() => marcar(propuesta, !elegidas.has(propuesta))}
            disabled={ocupado}
            className="pulsable rounded-md px-1 font-medium text-acento hover:bg-relleno disabled:cursor-not-allowed disabled:text-tenue"
          >
            {elegidas.has(propuesta) ? "Quitar la marca" : "Volver a marcarla"}
          </button>
        </p>
      )}
      {datos && (
        <p className="pie">
          Resaltado, lo que no es igual en {textoFila(referencia?.[FILA_ORIGINAL])}. Los datos
          de las filas que se quitan no se copian a la que se conserva.
          {sinVer > 0 &&
            ` Quedan ${plural(sinVer, "fila", "filas")} por ver${
              datos.filas.length >= MAXIMO
                ? `: sólo se puede elegir entre las primeras ${numero(MAXIMO)}`
                : ""
            }. Las que no marque también se quitan.`}
        </p>
      )}
      {vista.puedeVerMas && (
        <button
          type="button"
          onClick={vista.verMas}
          className="pulsable self-start rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
        >
          Ver más
        </button>
      )}

      <div className="flex flex-wrap gap-2 border-t border-borde pt-4">
        {decision ? (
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
              disabled={ocupado || elegidas.size === 0 || elegidas.size > MAXIMO}
              onClick={() => void decidir({ grupo, conservar: [...elegidas], todas: false })}
            >
              {elegidas.size === 0
                ? "Marque al menos una fila"
                : elegidas.size > MAXIMO
                  ? `Marque ${numero(MAXIMO)} filas como máximo`
                : `Conservar ${numero(elegidas.size)} y quitar ${numero(Math.max(total - elegidas.size, 0))}`}
            </Boton>
            <Boton
              tono="secundario"
              icono={<Users size={15} />}
              disabled={ocupado}
              onClick={() => void decidir({ grupo, conservar: [], todas: true })}
            >
              No son duplicados
            </Boton>
          </>
        )}
        {datos?.siguiente != null && (
          <Boton tono="sutil" disabled={aplicando} onClick={() => onIr(datos.siguiente!)}>
            Siguiente por revisar
          </Boton>
        )}
      </div>
    </div>
  );
}

function textoFila(fila: string | null | undefined): string {
  return fila ? `la fila ${fila}` : "la primera fila";
}
