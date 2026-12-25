import { Download } from "lucide-react";
import { useEffect } from "react";

import Boton from "../componentes/Boton";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import type { AccionConsolidar } from "../estado/consolidacion";
import { apiConsolidacion } from "../servicios/api";

interface Props {
  /** Se oculta donde el paso ya ofrece su propia descarga. */
  visible: boolean;
  despachar: (accion: AccionConsolidar) => void;
  asegurarSesion: () => Promise<string>;
  onEnMarcha: (enMarcha: boolean) => void;
}

/** La base con lo ya aplicado, al alcance en cualquier paso: tras «Cargar más archivos
 *  devueltos» no se puede volver a la pantalla de «Aplicado». */
export default function DescargaBase({
  visible,
  despachar,
  asegurarSesion,
  onEnMarcha,
}: Props) {
  const descarga = useGeneracion<"formato">({
    consultar: apiConsolidacion.progresoDescarga,
    recoger: apiConsolidacion.resultadoDescarga,
    alDescargar: () => despachar({ tipo: "descargado" }),
    alFallar: (mensaje) => despachar({ tipo: "error", valor: mensaje }),
    mensajeFallo: "No se pudo generar el archivo.",
    sinContacto: "Se perdió el contacto con la preparación del archivo.",
  });
  useEffect(() => onEnMarcha(descarga.enMarcha), [descarga.enMarcha, onEnMarcha]);

  if (!visible && !descarga.enMarcha) return null;
  return (
    <Tarjeta
      titulo="Su base actualizada"
      descripcion="Tiene los cambios que ya aplicó en esta sesión."
      className="mt-5"
    >
      <Boton
        tono="secundario"
        icono={<Download size={15} />}
        cargando={descarga.enMarcha}
        onClick={() => {
          despachar({ tipo: "error", valor: null });
          void descarga.generar("formato", asegurarSesion, (sesion) =>
            apiConsolidacion.generarDescarga(sesion, "formato"),
          );
        }}
      >
        Descargar la base actualizada
      </Boton>
      <EsperaGeneracion generacion={descarga} />
    </Tarjeta>
  );
}
