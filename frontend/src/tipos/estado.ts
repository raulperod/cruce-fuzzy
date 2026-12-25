/** Lo que responde `/api/estado` (sólo administradores). Nulo, lo que el equipo no dice. */

export interface AvisoServidor {
  codigo: string;
  titulo: string;
  que_hacer: string;
}

export interface EspacioServidor {
  libre: number;
  total: number;
}

export interface TrabajoServidor {
  trabajo: string;
  /** Vacío si la cuenta ya no existe. */
  nombre: string;
  en_cola: boolean;
  segundos: number;
  porcentaje: number;
}

export interface FallasServidor {
  trabajo: string;
  motivo: string;
  cuantas: number;
  /** Nula si el apunte está estropeado. */
  ultima: string | null;
}

export interface EstadoServidor {
  avisos: AvisoServidor[];
  equipo: {
    disco: EspacioServidor | null;
    memoria: EspacioServidor | null;
    temperatura: number | null;
    segundos_encendido: number | null;
    version: string | null;
  };
  copias: { ultima: string | null; cuantas: number; ocupan: number };
  trabajos: TrabajoServidor[];
  sesiones: number;
  fallas: FallasServidor[];
  /** El primer día que cuentan las fallas, en la hora del servidor. */
  desde: string;
}
