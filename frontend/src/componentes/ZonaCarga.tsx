import { ArrowDownToLine, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { bytes, duracion } from "../servicios/formato";
import Boton from "./Boton";

interface Props {
  /** Qué se carga, con su artículo: «el Archivo A», «los archivos a unir». */
  objeto: string;
  cargando: boolean;
  onArchivo: (archivo: File) => void;
  /** Admite soltar o elegir varios archivos de una vez; se avisa uno por uno. */
  multiple?: boolean;
  /** Versión en una línea, para cuando ya hay archivos cargados debajo. */
  compacta?: boolean;
  /** Sólo admite .xlsx, para lo que necesita el libro con su formato. */
  soloXlsx?: boolean;
}

const EXTENSIONES = ".csv,.xlsx,.xls";
// Desde este tamaño la subida se nota (por el túnel, 95 MB son más de un minuto): se
// dice cuánto se envía y cuánto lleva, en vez de un indicador que no dice nada.
const BYTES_SUBIDA_LARGA = 5 * 1024 * 1024;

/** Zona para soltar archivos. Mientras se arrastra encima, se tiñe y crece un
 *  poco hacia el puntero: anticipa que va a recibir el archivo antes de que
 *  se suelte. */
export default function ZonaCarga({
  objeto,
  cargando,
  onArchivo,
  multiple = false,
  compacta = false,
  soloXlsx = false,
}: Props) {
  const entrada = useRef<HTMLInputElement>(null);
  // En un teléfono no hay nada que arrastrar: el titular pide elegir.
  const [tactil] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(pointer: coarse)").matches,
  );
  const [encima, setEncima] = useState(false);
  // Lo que se está enviando: cuántos bytes y desde cuándo. No se sabe cuánto ha
  // llegado (fetch no lo dice), así que no se inventa un porcentaje.
  const [envio, setEnvio] = useState<{ bytes: number; desde: number } | null>(null);
  const [segundos, setSegundos] = useState(0);

  useEffect(() => {
    if (!cargando || !envio) {
      setSegundos(0);
      return;
    }
    const reloj = window.setInterval(
      () => setSegundos(Math.floor((Date.now() - envio.desde) / 1000)),
      1000,
    );
    return () => window.clearInterval(reloj);
  }, [cargando, envio]);

  function recibir(archivos: FileList | null) {
    if (!archivos) return;
    const elegidos = (multiple ? Array.from(archivos) : [archivos[0]]).filter(Boolean);
    setEnvio({
      bytes: elegidos.reduce((suma, archivo) => suma + archivo.size, 0),
      desde: Date.now(),
    });
    for (const archivo of elegidos) onArchivo(archivo);
  }

  const larga = envio !== null && envio.bytes >= BYTES_SUBIDA_LARGA;
  const textoCargando = larga
    ? `Enviando ${bytes(envio.bytes)} y leyéndolo…${segundos >= 3 ? ` Lleva ${duracion(segundos)}.` : ""}`
    : "Leyendo el archivo…";

  return (
    <div
      onDragOver={(evento) => {
        evento.preventDefault();
        setEncima(true);
      }}
      onDragLeave={(evento) => {
        // Pasar sobre el icono o el texto de dentro no es salir.
        if (!evento.currentTarget.contains(evento.relatedTarget as Node | null)) setEncima(false);
      }}
      onDrop={(evento) => {
        evento.preventDefault();
        setEncima(false);
        if (!cargando) recibir(evento.dataTransfer.files);
      }}
      className={`flex items-center justify-center rounded-tarjeta border-2 border-dashed ${
        compacta ? "flex-row gap-4 px-5 py-4 text-left" : "flex-col px-6 py-12 text-center"
      } transition-[background-color,border-color,scale] duration-150 ease-salida ${
        encima
          ? "motion-safe:scale-[1.01] border-acento bg-acento-suave"
          : "border-borde-fuerte bg-superficie"
      }`}
    >
      <span
        className={`flex shrink-0 items-center justify-center rounded-full transition-colors ${
          compacta ? "size-9" : "size-12"
        } ${
          encima ? "bg-acento-solido text-sobre-acento" : "bg-acento-suave text-acento"
        }`}
      >
        {cargando ? (
          <Loader2 size={compacta ? 17 : 22} className="animate-spin" />
        ) : (
          <ArrowDownToLine size={compacta ? 17 : 22} />
        )}
      </span>

      <div className={compacta ? "min-w-0 flex-1" : "mt-4"}>
        <p className={compacta ? "text-sm font-medium" : "titular"}>
          {cargando
            ? textoCargando
            : tactil
              ? `Elija ${objeto}`
              : `Arrastre aquí ${objeto}`}
        </p>
        <p className="pie mt-1">{soloXlsx ? "Libro de Excel .xlsx" : "CSV, XLSX o XLS"}</p>
      </div>

      <Boton
        type="button"
        tono="secundario"
        disabled={cargando}
        onClick={() => entrada.current?.click()}
        className={compacta ? "" : "mt-5"}
      >
        {multiple ? "Elegir archivos…" : "Elegir archivo…"}
      </Boton>

      <input
        ref={entrada}
        type="file"
        multiple={multiple}
        accept={soloXlsx ? ".xlsx" : EXTENSIONES}
        className="hidden"
        onChange={(evento) => {
          recibir(evento.target.files);
          evento.target.value = "";
        }}
      />
    </div>
  );
}
