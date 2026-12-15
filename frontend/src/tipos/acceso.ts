/** Espejo de `backend/modelos/acceso.py`: entrar, quién soy, cambiar la
 *  contraseña y la administración de usuarios. */

export type Papel = "administrador" | "usuario";

/** Cifras de `backend/config.py` que la pantalla anuncia y comprueba antes de
 *  enviar. Llegan con `YoRespuesta` para no tener aquí una copia que se quede
 *  vieja: quien decide sigue siendo el servidor, con su propio mensaje. */
export interface LimitesAcceso {
  longitud_minima_contrasena: number;
  longitud_maxima_contrasena: number;
  /** `minutos_expiracion_sesion`: lo que tardan en borrarse solos los archivos. */
  minutos_expiracion_sesion: number;
  /** `tamano_maximo_mb`: lo más que acepta el servidor por archivo. Es
   *  `CRUCE_TAMANO_MAXIMO_MB` del servidor (`config.py`; el instalador de la Pi lo
   *  baja si se pone el túnel): la interfaz no tiene copia propia. */
  tamano_maximo_mb: number;
  /** Días que vale una entrada con «Confiar en este navegador». */
  dias_navegador_confianza: number;
}

/** Quién está dentro. Con el control apagado, `autenticacion` es `false` y sólo
 *  vienen los límites: la aplicación se usa como siempre, sin entrar. */
export interface YoRespuesta {
  autenticacion: boolean;
  usuario?: string | null;
  nombre?: string | null;
  papel?: Papel | null;
  debe_cambiar: boolean;
  limites: LimitesAcceso;
}

/** Una persona que ya entró: `YoRespuesta` con el control activado. */
export interface Persona {
  usuario: string;
  nombre: string;
  papel: Papel;
  debe_cambiar: boolean;
  limites: LimitesAcceso;
}

export interface SolicitudEntrar {
  usuario: string;
  contrasena: string;
  /** «Confiar en este navegador»: la entrada vale varios días y sobrevive a
   *  cerrarlo. */
  confiar: boolean;
}

export interface SolicitudCambioContrasena {
  actual: string;
  nueva: string;
}

export interface UsuarioListado {
  usuario: string;
  nombre: string;
  papel: Papel;
  activo: boolean;
  /** Fecha ISO en UTC; nula si no hay bloqueo vigente. */
  bloqueado_hasta: string | null;
  ultimo_acceso: string | null;
}

export interface SolicitudAlta {
  usuario: string;
  nombre: string;
  papel: Papel;
  /** Sin ella, el servidor propone una temporal. */
  contrasena?: string | null;
}

/** Lo que no se envía no se toca. */
export interface SolicitudModificar {
  nombre?: string;
  papel?: Papel;
  activo?: boolean;
}

/** La temporal llega una sola vez: el servidor no la guarda en claro. */
export interface ContrasenaTemporalRespuesta {
  usuario: string;
  contrasena_temporal: string;
}

/** Espejo de las reglas del usuario de `backend/servicios/usuarios.py`. */
export const REGLA_USUARIO =
  "De 3 a 40 caracteres: letras sin acentos, números, punto, guion y guion bajo.";
