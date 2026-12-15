/** Avisos entre las pestañas de este navegador, que comparten la cookie de la
 *  entrada: si una sale o entra otra persona, las demás deben enterarse para
 *  no seguir enseñando el trabajo de quien ya no está.
 *
 *  Sólo viaja el tipo de aviso y, al entrar, el usuario. Nunca datos ni
 *  nombres de archivo. Sin `BroadcastChannel` (navegadores antiguos) no hace
 *  nada: la comprobación al volver a la pestaña (`visibilitychange`) cubre
 *  ese caso y los cambios hechos desde otro navegador. */

export type AvisoPestanas = { tipo: "salio" } | { tipo: "entro"; usuario: string };

const NOMBRE_CANAL = "cruce_fuzzy_acceso";

let canal: BroadcastChannel | null | undefined;

function obtenerCanal(): BroadcastChannel | null {
  if (canal === undefined) {
    try {
      canal = typeof BroadcastChannel === "function" ? new BroadcastChannel(NOMBRE_CANAL) : null;
    } catch {
      canal = null;
    }
  }
  return canal;
}

/** Avisa a las demás pestañas (la propia no lo recibe). */
export function anunciarPestanas(aviso: AvisoPestanas): void {
  try {
    obtenerCanal()?.postMessage(aviso);
  } catch {
    // Sin canal, las demás lo verán al volver a ellas.
  }
}

/** Escucha los avisos de las demás pestañas; devuelve la función que deja de escuchar. */
export function escucharPestanas(oyente: (aviso: AvisoPestanas) => void): () => void {
  const actual = obtenerCanal();
  if (!actual) return () => undefined;
  const alRecibir = (evento: MessageEvent<unknown>) => {
    const datos = evento.data as Partial<{ tipo: unknown; usuario: unknown }> | null;
    if (!datos || typeof datos !== "object") return;
    if (datos.tipo === "salio") oyente({ tipo: "salio" });
    else if (datos.tipo === "entro" && typeof datos.usuario === "string") {
      oyente({ tipo: "entro", usuario: datos.usuario });
    }
  };
  actual.addEventListener("message", alRecibir);
  return () => actual.removeEventListener("message", alRecibir);
}
