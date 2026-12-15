/** Las casillas que deciden qué diferencias se toleran al comparar la clave.
 *  Comunes a Consolidar y a Comparar dos versiones. */

import type { OpcionesClave as Opciones } from "../tipos/consolidacion";
import Interruptor from "./Interruptor";

export const OPCIONES_CLAVE: { clave: keyof Opciones; etiqueta: string; ayuda: string }[] = [
  {
    clave: "recortar_espacios",
    etiqueta: "Ignorar espacios sobrantes",
    ayuda: "«00123 » y «00123» son la misma fila",
  },
  {
    clave: "ignorar_mayusculas",
    etiqueta: "Ignorar mayúsculas",
    ayuda: "«abc-1» y «ABC-1» son la misma fila",
  },
  {
    clave: "ignorar_acentos",
    etiqueta: "Ignorar acentos",
    ayuda: "Útil si la clave lleva nombres dentro",
  },
  {
    clave: "ignorar_ceros_izquierda",
    etiqueta: "Ignorar ceros a la izquierda",
    ayuda: "Para cuando Excel convierte «007» en 7 al abrir y guardar",
  },
];

export default function OpcionesClave({
  valores,
  onCambio,
}: {
  valores: Opciones;
  onCambio: (clave: keyof Opciones, valor: boolean) => void;
}) {
  return (
    <div className="mt-1 grid gap-x-8 sm:grid-cols-2">
      {OPCIONES_CLAVE.map((opcion) => (
        <div
          key={opcion.clave}
          className="border-b border-borde last:border-b-0 sm:[&:nth-last-child(-n+2)]:border-b-0"
        >
          <Interruptor
            etiqueta={opcion.etiqueta}
            ayuda={opcion.ayuda}
            activo={valores[opcion.clave]}
            onCambio={(valor) => onCambio(opcion.clave, valor)}
          />
        </div>
      ))}
    </div>
  );
}
