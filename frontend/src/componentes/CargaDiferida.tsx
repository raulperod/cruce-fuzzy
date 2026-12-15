import { Loader2 } from "lucide-react";
import { Component, Suspense, type ReactNode } from "react";

import Alerta from "./Alerta";
import Boton from "./Boton";

/**
 * Lo que se carga sólo al abrirlo (cada asistente, Usuarios y Actividad): mientras
 * llega su código, «Cargando…»; si no llega (la red se cortó, o el servidor ya tiene
 * otra versión y el archivo que pedía esta página no existe), un aviso para recargar
 * en vez de una pantalla en blanco.
 */
export default function CargaDiferida({ children }: { children: ReactNode }) {
  return (
    <SiNoCarga>
      <Suspense
        fallback={
          <p className="flex items-center gap-2 py-10 text-sm text-tenue" role="status">
            <Loader2 size={16} aria-hidden className="animate-spin" />
            Cargando…
          </p>
        }
      >
        {children}
      </Suspense>
    </SiNoCarga>
  );
}

class SiNoCarga extends Component<{ children: ReactNode }, { fallo: boolean }> {
  state = { fallo: false };

  static getDerivedStateFromError() {
    return { fallo: true };
  }

  render() {
    if (!this.state.fallo) return this.props.children;
    return (
      <div className="py-6">
        <Alerta tono="error" titulo="No se pudo cargar esta parte de la aplicación">
          Puede que se haya cortado la conexión o que el servidor se acabe de actualizar.
          Recargue la página: lo que tenía en curso se recupera.
          <div className="mt-3">
            <Boton tono="secundario" onClick={() => window.location.reload()}>
              Recargar la página
            </Boton>
          </div>
        </Alerta>
      </div>
    );
  }
}
