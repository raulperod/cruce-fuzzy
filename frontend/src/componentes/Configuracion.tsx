/** Piezas de las configuraciones guardadas, comunes a los tres asistentes:
 *  la franja de «Usando…», las marcas de cada columna, el enlace para cargar
 *  y el botón para guardar. */

import { Check, FileJson, Save, Upload } from "lucide-react";
import { useId, useRef, useState } from "react";

import { claveCampo, descargarConfiguracion, porConfirmar } from "../servicios/configuracion";
import type {
  ArchivoConfiguracion,
  ColumnaResuelta,
  ConfiguracionEnUso,
} from "../tipos/configuracion";
import Alerta from "./Alerta";
import Boton from "./Boton";
import { CLASE_CAMPO, CLASE_ETIQUETA } from "./Campo";
import Dialogo from "./Dialogo";
import Etiqueta from "./Etiqueta";

/** Bajo el indicador de pasos, mientras se usa una configuración. */
export function FranjaConfiguracion({
  enUso,
  campos,
  onQuitar,
}: {
  enUso: ConfiguracionEnUso;
  /** Los campos que cuentan (los que se confirman). */
  campos: string[];
  onQuitar: () => void;
}) {
  const relevantes = enUso.columnas.filter((c) => campos.includes(c.campo));
  // Una sugerida que la persona confirmó cuenta ya como encontrada.
  const encontradas = relevantes.filter(
    (c) =>
      c.estado === "encontrada" ||
      (c.estado === "sugerida" && enUso.confirmadas.includes(claveCampo(c.campo, c.indice))),
  ).length;
  const pendientes = porConfirmar(enUso, campos).length;
  const conocidas = relevantes.filter((c) => c.estado !== "pendiente").length;
  return (
    <div className="mb-6">
      <Alerta tono="info" anunciar={false}>
        <span className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <span>
            <FileJson size={14} aria-hidden className="mr-1.5 inline align-[-2px]" />
            Usando «{enUso.nombre}»
            {conocidas > 0 && (
              <>
                {" · "}
                {encontradas} de {relevantes.length}{" "}
                {relevantes.length === 1 ? "columna encontrada" : "columnas encontradas"}
                {pendientes > 0 && `, ${pendientes} por confirmar`}
              </>
            )}
          </span>
          <Boton tono="sutil" tamano="compacto" onClick={onQuitar} className="shrink-0">
            Dejar de usarla
          </Boton>
        </span>
      </Alerta>
    </div>
  );
}

/** Junto a un selector: la columna se sugirió (falta confirmar) o no está. */
export function MarcaColumna({
  columna,
  enUso,
  valor,
  onConfirmar,
  onSeguirSinElla,
}: {
  columna: ColumnaResuelta | undefined;
  enUso: ConfiguracionEnUso | null;
  /** Lo elegido ahora en el selector: si ya hay algo, «no está» sobra. */
  valor?: string | null;
  onConfirmar: (clave: string) => void;
  /** Sólo en la columna exacta, que es opcional: si no está, hay que elegir otra o
   *  decir que se sigue sin ella. */
  onSeguirSinElla?: () => void;
}) {
  if (!columna || !enUso) return null;
  const clave = claveCampo(columna.campo, columna.indice);
  if (columna.estado === "sugerida" && !enUso.confirmadas.includes(clave)) {
    return (
      <span className="desplegar mt-1.5 flex flex-wrap items-center gap-2">
        <Etiqueta tono="alerta" titulo="Elegida por parecido: compruebe que es la correcta">
          Sugerida
        </Etiqueta>
        <span className="pie [overflow-wrap:anywhere]">
          La configuración decía «{columna.guardada}»; se parece {columna.parecido} de 100.
        </span>
        <Boton
          tono="sutil"
          tamano="compacto"
          onClick={() => onConfirmar(clave)}
          icono={<Check size={13} aria-hidden />}
        >
          Confirmar
        </Boton>
      </span>
    );
  }
  if (columna.estado === "ausente" && !valor && onSeguirSinElla) {
    // Ya decidido: repetir el aviso sólo estorbaría.
    if (enUso.confirmadas.includes(clave)) return null;
    return (
      <span className="desplegar mt-1.5 flex flex-wrap items-center gap-2">
        <span className="pie text-alerta">
          La configuración usaba “{columna.guardada}”, que no está en este archivo. Elija otra o
          siga sin ella.
        </span>
        <Boton tono="sutil" tamano="compacto" onClick={onSeguirSinElla}>
          Seguir sin columna exacta
        </Boton>
      </span>
    );
  }
  if (columna.estado === "ausente" && !valor) {
    return (
      <span className="desplegar pie mt-1.5 block text-alerta">
        La configuración usaba “{columna.guardada}”, que no está en este archivo. Elija otra.
      </span>
    );
  }
  return null;
}

/** Enlace para elegir un archivo de configuración. */
export function CargarConfiguracion({
  onArchivo,
  cargando = false,
}: {
  onArchivo: (archivo: File) => void;
  cargando?: boolean;
}) {
  const entrada = useRef<HTMLInputElement>(null);
  return (
    <div className="mt-3">
      <input
        ref={entrada}
        type="file"
        accept=".json,application/json"
        className="sr-only"
        tabIndex={-1}
        aria-hidden
        onChange={(evento) => {
          const archivo = evento.target.files?.[0];
          evento.target.value = "";
          if (archivo) onArchivo(archivo);
        }}
      />
      <Boton
        tono="sutil"
        tamano="compacto"
        disabled={cargando}
        onClick={() => entrada.current?.click()}
        icono={<Upload size={14} aria-hidden />}
      >
        Usar una configuración guardada
      </Boton>
    </div>
  );
}

/** «Guardar configuración»: pide un nombre y descarga el archivo. */
export function GuardarConfiguracion({
  nombreSugerido,
  construir,
  tono = "sutil",
}: {
  nombreSugerido: string;
  /** El archivo con el nombre que se elija. */
  construir: (nombre: string) => ArchivoConfiguracion;
  tono?: "sutil" | "secundario";
}) {
  const [abierto, setAbierto] = useState(false);
  const [nombre, setNombre] = useState(nombreSugerido);
  const [guardada, setGuardada] = useState(false);
  const id = useId();
  const valido = nombre.trim().length > 0 && nombre.trim().length <= 120;

  function guardar() {
    if (!valido) return;
    descargarConfiguracion(construir(nombre.trim()));
    setAbierto(false);
    setGuardada(true);
  }

  return (
    <>
      <Boton
        tono={tono}
        icono={<Save size={15} />}
        onClick={() => {
          // El campo admite 120 caracteres: con columnas de nombre largo, la
          // propuesta se recorta para que «Guardar» funcione a la primera.
          setNombre(nombreSugerido.slice(0, 120));
          setAbierto(true);
        }}
      >
        Guardar configuración
      </Boton>
      {guardada && (
        <p role="status" className="desplegar pie mt-2 basis-full">
          Configuración guardada. Para repetir esta tarea, cárguela en el paso 1.
        </p>
      )}
      <Dialogo
        abierto={abierto}
        titulo="Guardar configuración"
        textoConfirmar="Guardar"
        onConfirmar={guardar}
        onCancelar={() => setAbierto(false)}
        icono={<Save size={20} className="text-acento" />}
      >
        <p>
          Se descarga un archivo con las columnas y las opciones elegidas, sin ningún dato.
          Cárguelo la próxima vez en el paso 1.
        </p>
        <label htmlFor={id} className={`mt-4 block text-left ${CLASE_ETIQUETA}`}>
          Nombre
        </label>
        <input
          id={id}
          value={nombre}
          maxLength={120}
          onChange={(evento) => setNombre(evento.target.value)}
          onKeyDown={(evento) => {
            if (evento.key === "Enter") guardar();
          }}
          data-enfoque=""
          className={`mt-1.5 w-full ${CLASE_CAMPO}`}
        />
      </Dialogo>
    </>
  );
}
