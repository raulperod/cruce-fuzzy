import type { ReactNode } from "react";

type Tono = "exito" | "alerta" | "fallo" | "acento" | "neutro";

const TONOS: Record<Tono, string> = {
  exito: "bg-exito-suave text-exito",
  alerta: "bg-alerta-suave text-alerta",
  fallo: "bg-fallo-suave text-fallo",
  // El azul de acento sobre su fondo suave no llega a 4,5:1 con texto tan
  // pequeño; el azul oscuro sí (en modo oscuro es el claro, que también).
  acento: "bg-acento-suave text-acento-oscuro",
  // Para lo que no es ni bueno ni malo (una fila sin pareja): sin color de estado.
  neutro: "bg-relleno text-tinta",
};

interface Props {
  tono: Tono;
  titulo?: string;
  children: ReactNode;
}

/** Cápsula de estado: el estado del cruce (Cruzado / Sin cruce) y el tipo de
 *  cambio de la consolidación. El color dice el estado; el texto, qué es. */
export default function Etiqueta({ tono, titulo, children }: Props) {
  return (
    <span
      title={titulo}
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[0.6875rem] leading-4 font-semibold whitespace-nowrap ${TONOS[tono]}`}
    >
      {children}
    </span>
  );
}
