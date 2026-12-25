import { ArrowDown, ArrowUp, Download, Trash2, X } from "lucide-react";
import { useState } from "react";

import Alerta from "../src/componentes/Alerta";
import AvisoError from "../src/componentes/AvisoError";
import BarraProgreso from "../src/componentes/BarraProgreso";
import Boton, { type TonoBoton } from "../src/componentes/Boton";
import BotonIcono from "../src/componentes/BotonIcono";
import Campo, { CLASE_CAMPO, CLASE_CAMPO_COMPACTO } from "../src/componentes/Campo";
import Cifra, { CifraCompacta, GrupoCifras } from "../src/componentes/Cifra";
import ControlSegmentado from "../src/componentes/ControlSegmentado";
import Dialogo from "../src/componentes/Dialogo";
import EncabezadoPantalla from "../src/componentes/EncabezadoPantalla";
import { Cargando, Vacio } from "../src/componentes/estados";
import Etiqueta from "../src/componentes/Etiqueta";
import IconoTarea, { ASPECTO, type TareaConAspecto } from "../src/componentes/IconoTarea";
import IndicadorPasos from "../src/componentes/IndicadorPasos";
import Interruptor from "../src/componentes/Interruptor";
import { BarraAcciones, EncabezadoPaso, PistaAccion } from "../src/componentes/Pantalla";
import Plegable from "../src/componentes/Plegable";
import { CABECERA_TABLA, CELDA_TABLA, MARCO_TABLA, TABLA } from "../src/componentes/tabla";
import Tarjeta from "../src/componentes/Tarjeta";
import TarjetaOpcion from "../src/componentes/TarjetaOpcion";
import ZonaCarga from "../src/componentes/ZonaCarga";

const TONOS: [TonoBoton, string, string][] = [
  ["primario", "Continuar", "La acción del paso. Una por pantalla."],
  ["secundario", "Vista previa", "Lo demás que se puede hacer."],
  ["sutil", "Entendido", "Dentro de un aviso o de una fila."],
  ["peligro", "Quitar todo", "Borra algo que se puede volver a hacer."],
  ["peligro-sutil", "Terminar", "Lo mismo, donde no debe llamar la atención."],
  ["peligro-lleno", "Borrar", "Sólo para confirmar en un diálogo."],
];

export function Botones() {
  return (
    <>
      <Tarjeta titulo="Tonos">
        <ul className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
          {TONOS.map(([tono, texto, uso]) => (
            <li key={tono} className="flex items-center gap-4">
              <span className="w-32 shrink-0">
                <Boton tono={tono}>{texto}</Boton>
              </span>
              <span className="min-w-0">
                <span className="block font-mono text-xs">{tono}</span>
                <span className="pie block">{uso}</span>
              </span>
            </li>
          ))}
        </ul>
      </Tarjeta>
      <Tarjeta titulo="Estados y tamaños">
        <div className="flex flex-wrap items-center gap-3">
          <Boton icono={<Download size={15} />}>Con icono</Boton>
          <Boton cargando>Trabajando</Boton>
          <Boton disabled>Desactivado</Boton>
          <Boton tono="secundario" tamano="compacto">
            Compacto
          </Boton>
          <BotonIcono etiqueta="Subir" icono={<ArrowUp size={16} />} />
          <BotonIcono etiqueta="Bajar" icono={<ArrowDown size={16} />} />
          <BotonIcono etiqueta="Quitar" tono="peligro" icono={<Trash2 size={16} />} />
          <BotonIcono etiqueta="Cerrar" tono="cerrar" icono={<X size={16} />} />
        </div>
      </Tarjeta>
    </>
  );
}

export function Formularios() {
  const [vista, setVista] = useState("todas");
  const [regla, setRegla] = useState("primera");
  const [activo, setActivo] = useState(true);
  const [marcada, setMarcada] = useState(true);
  const [umbral, setUmbral] = useState(85);
  return (
    <>
      <Tarjeta titulo="Campos">
        <div className="grid gap-5 sm:grid-cols-2">
          <Campo etiqueta="Nombre de la configuración" ayuda="Así aparecerá en la lista.">
            <input className={`w-full ${CLASE_CAMPO}`} defaultValue="Cierre mensual" />
          </Campo>
          <Campo etiqueta="Columna que identifica cada fila">
            <select className={`w-full ${CLASE_CAMPO}`} defaultValue="FOLIO">
              <option>FOLIO</option>
              <option>NOMBRE</option>
            </select>
          </Campo>
          <Campo etiqueta="Desactivado">
            <input disabled className={`w-full ${CLASE_CAMPO}`} defaultValue="Hoja1" />
          </Campo>
          <Campo etiqueta="Compacto, junto a otro control">
            <select className={CLASE_CAMPO_COMPACTO}>
              <option>Hoja1</option>
              <option>Hoja2</option>
            </select>
          </Campo>
        </div>
      </Tarjeta>
      <Tarjeta titulo="Elegir">
        <div className="flex flex-col gap-6">
          <ControlSegmentado
            etiqueta="Filas que se ven"
            opciones={[
              { valor: "todas", etiqueta: "Todas", cuenta: 120 },
              { valor: "cruzadas", etiqueta: "Cruzadas", cuenta: 112 },
              { valor: "sin", etiqueta: "Sin cruce", cuenta: 8 },
            ]}
            valor={vista}
            onCambio={setVista}
          />
          <div role="radiogroup" aria-label="Qué fila se conserva" className="grid gap-2.5 sm:grid-cols-3">
            <TarjetaOpcion
              grupo="kit-regla"
              titulo="La primera"
              elegida={regla === "primera"}
              onElegir={() => setRegla("primera")}
            >
              La que aparece antes en el archivo.
            </TarjetaOpcion>
            <TarjetaOpcion
              grupo="kit-regla"
              titulo="La más completa"
              elegida={regla === "completa"}
              onElegir={() => setRegla("completa")}
            >
              La que tiene menos celdas vacías.
            </TarjetaOpcion>
            <TarjetaOpcion
              grupo="kit-regla"
              titulo="La más reciente"
              elegida={false}
              onElegir={() => undefined}
              disabled
            >
              Hace falta una columna de fecha.
            </TarjetaOpcion>
          </div>
          <div className="grid gap-x-8 sm:grid-cols-2">
            <Interruptor
              etiqueta="Ignorar los acentos"
              ayuda="Para algo que se enciende o se apaga."
              activo={activo}
              onCambio={setActivo}
            />
            <label className="flex cursor-pointer items-center gap-3 py-3 text-sm">
              <input
                type="checkbox"
                checked={marcada}
                onChange={(evento) => setMarcada(evento.target.checked)}
              />
              Una casilla, para elegir de una lista
            </label>
          </div>
          <label className="block text-sm">
            Cuánto deben parecerse: <strong className="tabular-nums">{umbral}</strong>
            <input
              type="range"
              min={0}
              max={100}
              value={umbral}
              onChange={(evento) => setUmbral(Number(evento.target.value))}
              style={{ "--valor": `${umbral}%` } as React.CSSProperties}
              className="mt-3 block w-full"
            />
          </label>
        </div>
      </Tarjeta>
      <ZonaCarga objeto="el archivo" cargando={false} onArchivo={() => undefined} />
    </>
  );
}

export function Avisos() {
  return (
    <>
      <div className="grid items-start gap-3 lg:grid-cols-2">
        <Alerta tono="exito" titulo="El archivo está listo">
          Qué se hizo y cuánto.
        </Alerta>
        <Alerta tono="aviso" titulo="Revise 3 fechas" anunciar={false}>
          Algo que conviene mirar, pero no impide seguir.
        </Alerta>
        <Alerta tono="info">Una aclaración. Úsela poco: si es de una línea, basta un texto «pie».</Alerta>
        <AvisoError mensaje="El archivo no tiene filas. Ábralo en Excel, compruebe que hay datos y vuelva a cargarlo." />
      </div>
      <Tarjeta titulo="Etiquetas" descripcion="Una o dos palabras. Lo largo va como texto, debajo.">
        <div className="flex flex-wrap gap-2">
          <Etiqueta tono="exito">Cruzado</Etiqueta>
          <Etiqueta tono="alerta">Dudoso</Etiqueta>
          <Etiqueta tono="fallo">Repetida</Etiqueta>
          <Etiqueta tono="acento">Recomendado</Etiqueta>
          <Etiqueta tono="neutro">Vacía</Etiqueta>
        </div>
      </Tarjeta>
      <Tarjeta titulo="Esperar y no encontrar nada">
        <div className="grid items-start gap-6 lg:grid-cols-3">
          <Cargando>Analizando la columna…</Cargando>
          <Vacio
            accion={
              <Boton tono="secundario" tamano="compacto">
                Quitar los filtros
              </Boton>
            }
          >
            Ninguna fila cumple con estos filtros.
          </Vacio>
          <BarraProgreso
            progreso={{
              id_tarea: "",
              estado: "ejecutando",
              fase: "Comparando valores",
              procesadas: 6200,
              totales: 10000,
              porcentaje: 62,
              segundos_transcurridos: 8,
              segundos_restantes: 5,
              codigo_error: null,
              mensaje_error: null,
            }}
          />
        </div>
      </Tarjeta>
    </>
  );
}

export function Datos() {
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-3">
        <Cifra etiqueta="Filas" valor="12,480" />
        <Cifra etiqueta="Cruzadas" valor="11,902" detalle="95 %" tono="exito" />
        <Cifra etiqueta="Dudosas" valor="38" tono="alerta" />
      </div>
      <Tarjeta titulo="Tabla" descripcion="Se desplaza dentro de su recuadro; la página, nunca.">
        <div className={MARCO_TABLA}>
          <table className={TABLA}>
            <thead>
              <tr>
                <th className={CABECERA_TABLA}>Folio</th>
                <th className={CABECERA_TABLA}>Nombre</th>
                <th className={CABECERA_TABLA}>Estado</th>
                <th className={`${CABECERA_TABLA} text-right`}>Parecido</th>
              </tr>
            </thead>
            <tbody>
              {[
                ["00123", "Ana María López", 98],
                ["00124", "José Pérez Ruiz", 86],
              ].map(([folio, nombre, parecido]) => (
                <tr key={folio} className="hover:bg-relleno/60">
                  <td className={`${CELDA_TABLA} tabular-nums`}>{folio}</td>
                  <td className={CELDA_TABLA}>{nombre}</td>
                  <td className={CELDA_TABLA}>
                    <Etiqueta tono={Number(parecido) > 90 ? "exito" : "alerta"}>
                      {Number(parecido) > 90 ? "Cruzado" : "Dudoso"}
                    </Etiqueta>
                  </td>
                  <td className={`${CELDA_TABLA} text-right tabular-nums`}>{parecido}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <GrupoCifras>
          <CifraCompacta etiqueta="Con dato" valor="118" />
          <CifraCompacta etiqueta="Distintos" valor="97" />
          <CifraCompacta etiqueta="Vacíos" valor="2" tono="alerta" />
        </GrupoCifras>
      </Tarjeta>
      <Plegable titulo="Opciones avanzadas" resumen="Lo que casi nadie necesita cambiar.">
        <p className="text-sm">Contenido que se abre sin mover lo de arriba.</p>
      </Plegable>
    </>
  );
}

export function Estructura() {
  const [paso, setPaso] = useState(2);
  const [abierto, setAbierto] = useState<"normal" | "destructivo" | null>(null);
  return (
    <>
      <Tarjeta titulo="Las tareas" descripcion="Un color y un símbolo cada una, en todas partes.">
        <ul className="flex flex-wrap gap-4">
          {(Object.keys(ASPECTO) as TareaConAspecto[]).map((tarea) => (
            <li key={tarea} className="flex items-center gap-2 text-sm">
              <IconoTarea tarea={tarea} />
              {tarea}
            </li>
          ))}
        </ul>
      </Tarjeta>
      <Tarjeta titulo="Pasos de un asistente">
        <IndicadorPasos
          actual={paso}
          onIr={setPaso}
          alcanzable={() => true}
          pasos={[
            { numero: 1, titulo: "Archivo" },
            { numero: 2, titulo: "Columnas" },
            { numero: 3, titulo: "Resultado" },
          ]}
        />
      </Tarjeta>
      <div>
        <EncabezadoPaso
          titulo="Título del paso"
          descripcion="Qué se decide aquí, en una frase."
          naturaleza="lectura"
        />
        <BarraAcciones atras={<Boton tono="secundario">Atrás</Boton>} ranura={() => undefined}>
          <PistaAccion>Dice qué falta cuando el botón está apagado.</PistaAccion>
          <Boton disabled>Continuar</Boton>
        </BarraAcciones>
      </div>
      <Tarjeta>
        <EncabezadoPantalla
          titulo="Una pantalla que no es un paso"
          descripcion="Usuarios, Actividad, Estado del servidor."
          onVolver={() => undefined}
        />
        <div className="flex flex-wrap gap-3">
          <Boton tono="secundario" onClick={() => setAbierto("normal")}>
            Abrir un diálogo
          </Boton>
          <Boton tono="peligro" onClick={() => setAbierto("destructivo")}>
            Abrir uno que borra
          </Boton>
        </div>
      </Tarjeta>
      <Dialogo
        abierto={abierto !== null}
        titulo={abierto === "destructivo" ? "¿Borrar los archivos?" : "¿Aplicar 12 cambios?"}
        textoConfirmar={abierto === "destructivo" ? "Borrar" : "Aplicar"}
        destructivo={abierto === "destructivo"}
        onConfirmar={() => setAbierto(null)}
        onCancelar={() => setAbierto(null)}
      >
        El botón dice lo que va a pasar, nunca «Aceptar».
      </Dialogo>
    </>
  );
}
