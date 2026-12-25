import {
  LIMITES_PRESENTACION,
  PRESENTACION_INICIAL,
  type Presentacion,
  type Trama,
} from "../../tipos/reglas";
import Campo, { CLASE_CAMPO } from "../Campo";
import ElegirRelleno from "./ElegirRelleno";

interface Props {
  presentacion: Presentacion;
  onCambiar: (presentacion: Presentacion) => void;
  /** Las reglas de dependencia también pintan las celdas bloqueadas. */
  conColorBloqueada: boolean;
  /** Excel sólo tiene un mensaje de error por columna: el de la primera regla
   *  que valida (las «obligatoria si» no validan). Ésta no es esa regla. */
  mensajeIgnorado: boolean;
  /** Los colores y tramas de la columna son los de su primera regla, y ésta no lo es. */
  coloresIgnorados?: boolean;
}

type CampoTexto = keyof typeof LIMITES_PRESENTACION;

/** Los mensajes que Excel enseña y los colores y tramas con que pinta las celdas. */
export default function EditorPresentacion({
  presentacion,
  onCambiar,
  conColorBloqueada,
  mensajeIgnorado,
  coloresIgnorados = false,
}: Props) {
  // Una presentación guardada antes de las tramas (en la pestaña) no las trae.
  const p: Presentacion = { ...PRESENTACION_INICIAL, ...presentacion };

  function texto(campo: CampoTexto, etiqueta: string, multilinea: boolean) {
    const limite = LIMITES_PRESENTACION[campo];
    const valor = presentacion[campo];
    const alCambiar = (nuevo: string) => onCambiar({ ...presentacion, [campo]: nuevo });
    return (
      <Campo etiqueta={`${etiqueta} (${valor.length} de ${limite})`}>
        {multilinea ? (
          <textarea
            rows={2}
            maxLength={limite}
            value={valor}
            onChange={(evento) => alCambiar(evento.target.value)}
            className={`${CLASE_CAMPO} w-full`}
          />
        ) : (
          <input
            type="text"
            maxLength={limite}
            value={valor}
            onChange={(evento) => alCambiar(evento.target.value)}
            className={`${CLASE_CAMPO} w-full`}
          />
        )}
      </Campo>
    );
  }

  return (
    <details className="rounded-control border border-borde px-3 py-2">
      <summary className="cursor-pointer text-nota font-medium text-acento-oscuro">
        Mensajes, colores y tramas
      </summary>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {texto("titulo_error", "Título del aviso de error", false)}
        {texto("mensaje_error", "Mensaje de error", true)}
        {mensajeIgnorado && (
          <p className="pie sm:col-span-2">
            Excel muestra un solo mensaje por columna y en ésta se usa el de otra regla: este
            mensaje no se usará.
          </p>
        )}
        {texto("titulo_ayuda", "Título de la ayuda", false)}
        {texto("mensaje_ayuda", "Mensaje de ayuda", true)}
        <p className="pie sm:col-span-2">
          Si deja en blanco el mensaje de error, se escribe uno claro con la regla.
        </p>
      </div>
      <div className="mt-3 grid gap-4 sm:grid-cols-2">
        <ElegirRelleno
          etiqueta="Celda con error"
          trama={p.trama_error}
          colorTrama={p.color_trama_error}
          colorFondo={p.color_error}
          onCambiar={({ trama, colorTrama, colorFondo }) =>
            onCambiar({
              ...p,
              trama_error: trama as Trama,
              color_trama_error: colorTrama,
              color_error: colorFondo,
            })
          }
        />
        {conColorBloqueada && (
          <ElegirRelleno
            etiqueta="Celda que no se debe llenar"
            trama={p.trama_bloqueada}
            colorTrama={p.color_trama_bloqueada}
            colorFondo={p.color_bloqueada}
            onCambiar={({ trama, colorTrama, colorFondo }) =>
              onCambiar({
                ...p,
                trama_bloqueada: trama as Trama,
                color_trama_bloqueada: colorTrama,
                color_bloqueada: colorFondo,
              })
            }
          />
        )}
        <ElegirRelleno
          etiqueta="Campo pendiente (mientras esté vacío)"
          trama={p.trama_pendiente}
          colorTrama={p.color_trama_pendiente}
          colorFondo={p.color_pendiente}
          permitirNinguna
          onCambiar={({ trama, colorTrama, colorFondo }) =>
            onCambiar({
              ...p,
              trama_pendiente: trama,
              color_trama_pendiente: colorTrama,
              color_pendiente: colorFondo,
            })
          }
        />
        <p className="pie sm:col-span-2">
          El campo pendiente se marca mientras la celda está vacía; el error y la celda que no
          se debe llenar se ven por encima de esa marca.
        </p>
        {coloresIgnorados && (
          <p className="pie sm:col-span-2">
            Los colores y tramas de la columna son los de su primera regla: éstos no se usarán.
          </p>
        )}
      </div>
    </details>
  );
}
