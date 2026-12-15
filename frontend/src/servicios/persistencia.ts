/** Guarda el estado de los asistentes en `sessionStorage` para que recargar la
 *  página no tire el trabajo: la sesión del servidor sigue viva un rato
 *  (`minutos_expiracion_sesion`), y sin esto la interfaz la olvidaba al primer F5.
 *
 *  Es `sessionStorage` y no `localStorage` a propósito: dura lo que la pestaña,
 *  igual que el trabajo, y no deja rastro de nombres de archivo en el equipo
 *  una vez cerrada. Todo va entre try/catch: en una ventana privada o con el
 *  almacenamiento bloqueado simplemente no se recuerda nada. */

const PREFIJO = "cruce_fuzzy.";

/** Los `Set` no sobreviven a JSON: se guardan como lista marcada. */
function serializar(_clave: string, valor: unknown): unknown {
  return valor instanceof Set ? { __conjunto: [...valor] } : valor;
}

function revivir(_clave: string, valor: unknown): unknown {
  if (valor && typeof valor === "object" && "__conjunto" in valor) {
    return new Set((valor as { __conjunto: unknown[] }).__conjunto);
  }
  return valor;
}

export function leerGuardado<T>(clave: string): T | null {
  try {
    const texto = sessionStorage.getItem(PREFIJO + clave);
    return texto ? (JSON.parse(texto, revivir) as T) : null;
  } catch {
    return null;
  }
}

export function guardar(clave: string, valor: unknown): void {
  try {
    sessionStorage.setItem(PREFIJO + clave, JSON.stringify(valor, serializar));
  } catch {
    // Sin almacenamiento, recargar volverá a empezar; no es un error.
  }
}

export function borrarGuardados(): void {
  try {
    for (const clave of Object.keys(sessionStorage)) {
      if (clave.startsWith(PREFIJO)) sessionStorage.removeItem(clave);
    }
  } catch {
    // Nada que borrar si no hay almacenamiento.
  }
}

export function borrarGuardado(clave: string): void {
  try {
    sessionStorage.removeItem(PREFIJO + clave);
  } catch {
    // Nada que borrar si no hay almacenamiento.
  }
}

/** Quién entró por última vez en esta pestaña. Va fuera del prefijo de las
 *  tareas a propósito: `borrarGuardados` no debe olvidarlo, porque es lo que
 *  permite saber, cuando la entrada caduca y alguien vuelve a entrar, si es la
 *  misma persona (se sigue donde estaba) u otra (se borra todo antes de
 *  mostrar nada). */
const CLAVE_PERSONA = "cruce_fuzzy_acceso.persona";

export function leerUltimaPersona(): string | null {
  try {
    return sessionStorage.getItem(CLAVE_PERSONA);
  } catch {
    return null;
  }
}

export function guardarUltimaPersona(usuario: string): void {
  try {
    sessionStorage.setItem(CLAVE_PERSONA, usuario);
  } catch {
    // Sin almacenamiento tampoco hay estado guardado que proteger.
  }
}

export function olvidarUltimaPersona(): void {
  try {
    sessionStorage.removeItem(CLAVE_PERSONA);
  } catch {
    // Nada que borrar si no hay almacenamiento.
  }
}
