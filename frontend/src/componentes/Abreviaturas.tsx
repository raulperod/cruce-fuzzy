/** «Tratar igual las abreviaturas»: el interruptor, la lista incluida y las de cada quien. */

import { Plus, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { api } from "../servicios/api";
import type { ClaseDeAbreviaturas, Equivalencia, OpcionesNormalizacion } from "../tipos/api";
import Boton from "./Boton";
import BotonIcono from "./BotonIcono";
import { CLASE_CAMPO } from "./Campo";
import Interruptor from "./Interruptor";
import Tarjeta from "./Tarjeta";

/** El mismo tope que en el servidor, que es quien decide. */
const MAXIMO = 200;

// La lista no cambia mientras corre el servidor: se pide una vez, al abrirla. Si falla, se
// olvida para volver a pedirla.
let promesa: Promise<ClaseDeAbreviaturas[]> | null = null;
function listaIncluida(): Promise<ClaseDeAbreviaturas[]> {
  promesa ??= api.abreviaturas().catch((error: unknown) => {
    promesa = null;
    throw error;
  });
  return promesa;
}

interface Props {
  normalizacion: OpcionesNormalizacion;
  onActivar: (activas: boolean) => void;
  onEquivalencias: (valor: Equivalencia[]) => void;
}

export default function Abreviaturas({ normalizacion, onActivar, onEquivalencias }: Props) {
  // Una pestaña abierta antes de esta versión guardó la limpieza sin estos campos.
  const activas = normalizacion.abreviaturas ?? false;
  const propias = normalizacion.equivalencias ?? [];
  const [abierta, setAbierta] = useState(false);
  const [lista, setLista] = useState<ClaseDeAbreviaturas[] | "falla" | null>(null);
  const filas = useRef<HTMLUListElement>(null);
  const anadir = useRef<HTMLDivElement>(null);
  const anadida = useRef(false);

  useEffect(() => {
    if (!abierta) return;
    let vigente = true;
    listaIncluida()
      .then((valor) => vigente && setLista(valor))
      .catch(() => vigente && setLista("falla"));
    return () => {
      vigente = false;
    };
  }, [abierta]);

  // Al agregar una fila, se empieza a escribir en ella.
  useEffect(() => {
    if (!anadida.current) return;
    anadida.current = false;
    filas.current?.querySelector<HTMLInputElement>("li:last-child input")?.focus();
  }, [propias.length]);

  const cambiar = (indice: number, cambio: Partial<Equivalencia>) =>
    onEquivalencias(propias.map((e, i) => (i === indice ? { ...e, ...cambio } : e)));

  return (
    <Tarjeta
      titulo="Abreviaturas"
      descripcion="Sólo para comparar: sus datos se muestran y se descargan como vienen."
    >
      <div className="-mt-3">
        <Interruptor
          etiqueta="Tratar igual las abreviaturas"
          ayuda="«FCO. HDEZ.» se compara como «FRANCISCO HERNÁNDEZ»"
          activo={activas}
          onCambio={onActivar}
        />
      </div>

      {activas && (
        <div className="space-y-4 border-t border-borde pt-4">
          <details onToggle={(evento) => setAbierta(evento.currentTarget.open)}>
            <summary className="cursor-pointer text-sm font-medium text-acento-oscuro">
              Ver la lista incluida
            </summary>
            {lista === "falla" ? (
              <p className="pie mt-2">No se pudo cargar la lista. Ciérrela y vuelva a abrirla.</p>
            ) : (
              <div
                role="region"
                aria-label="Abreviaturas incluidas"
                tabIndex={0}
                className="mt-3 max-h-72 space-y-4 overflow-y-auto pr-2"
              >
                {(lista ?? []).map((clase) => (
                  <section key={clase.nombre}>
                    <h4 className="text-sm font-semibold">{clase.nombre}</h4>
                    <ul className="mt-1 grid gap-x-5 gap-y-1 text-sm sm:grid-cols-2">
                      {clase.palabras.map((palabra) => (
                        <li key={palabra.significado}>
                          {palabra.significado}
                          <span className="text-tenue"> · {palabra.abreviaturas.join(", ")}</span>
                        </li>
                      ))}
                    </ul>
                  </section>
                ))}
                <p className="pie">
                  «No.» y «N°» cuentan como «Número» sólo delante de una cifra.
                </p>
              </div>
            )}
          </details>

          <div className="space-y-2.5">
            <h4 className="text-sm font-semibold">Las suyas</h4>
            <p className="pie">
              Mandan sobre la lista. Para que una de ella no se use, escríbala igual en los dos
              lados: «sec» y «sec».
            </p>
            {propias.length > 0 && (
              <ul ref={filas} className="space-y-2">
                {propias.map((equivalencia, indice) => (
                  // Las filas no tienen identidad propia: el índice es su clave.
                  <li key={indice} className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)_auto] items-center gap-2">
                    <input
                      type="text"
                      maxLength={40}
                      value={equivalencia.abreviatura}
                      placeholder="SEP"
                      aria-label={`Abreviatura ${indice + 1}`}
                      onChange={(evento) => cambiar(indice, { abreviatura: evento.target.value })}
                      className={`${CLASE_CAMPO} w-full`}
                    />
                    <input
                      type="text"
                      maxLength={120}
                      value={equivalencia.significado}
                      placeholder="Secretaría de Educación Pública"
                      aria-label={`Significado de la abreviatura ${indice + 1}`}
                      onChange={(evento) => cambiar(indice, { significado: evento.target.value })}
                      className={`${CLASE_CAMPO} w-full`}
                    />
                    <BotonIcono
                      etiqueta={`Quitar la abreviatura ${indice + 1}`}
                      tono="peligro"
                      icono={<Trash2 size={14} aria-hidden />}
                      onClick={() => {
                        onEquivalencias(propias.filter((_, i) => i !== indice));
                        // La fila desaparece con su botón: el foco no se queda en el aire.
                        anadir.current?.querySelector("button")?.focus();
                      }}
                    />
                  </li>
                ))}
              </ul>
            )}
            <div ref={anadir}>
              <Boton
                tono="secundario"
                icono={<Plus size={14} />}
                disabled={propias.length >= MAXIMO}
                onClick={() => {
                  anadida.current = true;
                  onEquivalencias([...propias, { abreviatura: "", significado: "" }]);
                }}
              >
                Añadir una abreviatura
              </Boton>
            </div>
          </div>
        </div>
      )}
    </Tarjeta>
  );
}
