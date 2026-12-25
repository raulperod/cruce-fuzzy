import { Eye, PenLine } from "lucide-react";
import { createContext, useContext, useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

export type Direccion = "adelante" | "atras";

/** De qué lado entra el paso nuevo: avanzar entra desde la derecha y
 *  retroceder desde la izquierda, así el contenido viene de donde está en la
 *  secuencia. Además vuelve arriba: una pantalla nueva empieza por su título. */
export function useDireccionPaso(paso: number): Direccion {
  // La dirección se recuerda hasta el siguiente cambio de paso. Calculada en cada
  // pintado, después de «Atrás» volvía a ser «adelante» y el paso entraba otra vez
  // al teclear cualquier cosa.
  const ultimo = useRef<{ paso: number; direccion: Direccion }>({ paso, direccion: "adelante" });
  if (paso !== ultimo.current.paso) {
    ultimo.current = { paso, direccion: paso > ultimo.current.paso ? "adelante" : "atras" };
  }

  const visto = useRef(paso);
  useEffect(() => {
    if (paso !== visto.current) window.scrollTo({ top: 0 });
    visto.current = paso;
  }, [paso]);

  return ultimo.current.direccion;
}

interface PropsEncabezado {
  titulo: string;
  descripcion: string;
  /** Si el paso sólo lee el archivo o escribe sobre él. Se dice donde importa:
   *  en el paso que entrega el resultado de cada tarea. */
  naturaleza?: "lectura" | "escritura";
  /** Otro texto para la marca de sólo lectura (p. ej. con dos archivos). */
  textoLectura?: string;
}

/** Dónde estoy: el nombre del paso en grande. La posición ya la dice el
 *  indicador de pasos de arriba; repetirla encima del título era ruido.
 *
 *  Al montarse (cada cambio de paso monta uno nuevo) se lleva el foco al
 *  título: quien navega con teclado o lector de pantalla oye adónde llegó
 *  en vez de quedarse en el botón de la barra. */
export function EncabezadoPaso({
  titulo,
  descripcion,
  naturaleza,
  textoLectura = "Sólo lectura: el archivo que subió no se modifica",
}: PropsEncabezado) {
  const encabezado = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    encabezado.current?.focus({ preventScroll: true });
  }, []);

  return (
    <header className="mb-6">
      <h2 ref={encabezado} tabIndex={-1} className="titulo-grande outline-none">
        {titulo}
      </h2>
      <p className="mt-1.5 max-w-2xl text-cuerpo leading-relaxed text-tenue">
        {descripcion}
      </p>
      {naturaleza === "escritura" && (
        // Escribir sobre un registro oficial no puede parecerse a leerlo: lleva
        // el color de la tarea y lo dice con todas las letras.
        <p className="mt-3 inline-flex items-center gap-2 rounded-full bg-acento-suave py-1 pr-3 pl-2.5 text-nota font-semibold text-acento-oscuro">
          <PenLine size={14} aria-hidden />
          Este paso escribe en su base · se puede deshacer
        </p>
      )}
      {naturaleza === "lectura" && (
        <p className="mt-3 inline-flex items-center gap-2 rounded-full bg-relleno py-1 pr-3 pl-2.5 text-nota font-medium text-tinta">
          <Eye size={14} aria-hidden />
          {textoLectura}
        </p>
      )}
    </header>
  );
}

/** Barra flotante de material con las acciones del paso: siempre a mano,
 *  con el contenido pasando por debajo. Atrás a la izquierda y la acción
 *  principal a la derecha, en todos los pasos y en los tres asistentes.
 *
 *  La acción principal casi siempre vive dentro del paso (ejecutar, aplicar,
 *  descargar), que es quien tiene su estado. Para que aun así aparezca aquí,
 *  el asistente reparte con `RanuraAccion` el hueco de la derecha y el paso lo
 *  ocupa con `AccionPrincipal`: se pinta en la barra, pero sigue siendo del
 *  paso. */
export function BarraAcciones({
  atras,
  ranura,
  children,
}: {
  atras: ReactNode;
  ranura: (elemento: HTMLDivElement | null) => void;
  children?: ReactNode;
}) {
  return (
    <nav
      aria-label="Acciones del paso"
      className="material sticky bottom-4 z-20 mt-8 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 rounded-dialogo px-3 py-2.5 shadow-barra"
    >
      {atras}
      {/* En el teléfono este grupo se disuelve en la barra, para que la pista
          pueda ocupar su propia fila encima de los botones. */}
      <div className="contents sm:flex sm:min-w-0 sm:items-center sm:justify-end sm:gap-3">
        {/* Primero lo del paso (secundarias y pistas), después lo del asistente:
            así el botón principal queda siempre en el extremo derecho. */}
        <div ref={ranura} className="contents max-sm:[&>button:last-child]:ml-auto" />
        {children}
      </div>
    </nav>
  );
}

export const RanuraAccion = createContext<HTMLElement | null>(null);

/** Pinta su contenido en el hueco derecho de la barra del asistente. */
export function AccionPrincipal({ children }: { children: ReactNode }) {
  const ranura = useContext(RanuraAccion);
  return ranura ? createPortal(children, ranura) : null;
}

/** Explica, al lado de un botón desactivado, qué falta para poder usarlo.
 *  Un botón gris sin motivo obliga a adivinar. */
export function PistaAccion({ children }: { children: ReactNode }) {
  return (
    <p className="pie order-first basis-full px-1 text-center text-xs leading-snug text-balance sm:order-none sm:max-w-[22rem] sm:basis-auto sm:px-0 sm:text-right sm:text-nota">
      {children}
    </p>
  );
}
