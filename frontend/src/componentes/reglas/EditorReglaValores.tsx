import { Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import type { OperadorValor, ReglaValores, TipoValor } from "../../tipos/reglas";
import Boton from "../Boton";
import Campo, { CLASE_CAMPO } from "../Campo";
import EditorPresentacion from "./EditorPresentacion";


const TIPOS: { valor: TipoValor; texto: string }[] = [
  { valor: "lista", texto: "Una de estas opciones (lista)" },
  { valor: "entero", texto: "Número entero" },
  { valor: "decimal", texto: "Número con decimales" },
  { valor: "fecha", texto: "Fecha" },
  { valor: "hora", texto: "Hora" },
];

const OPERADORES: { valor: OperadorValor; texto: string }[] = [
  { valor: "entre", texto: "está entre" },
  { valor: "mayor_que", texto: "es mayor que" },
  { valor: "menor_que", texto: "es menor que" },
  { valor: "mayor_o_igual", texto: "es mayor o igual que" },
  { valor: "menor_o_igual", texto: "es menor o igual que" },
  { valor: "igual_a", texto: "es igual a" },
];

function analizarLista(texto: string): string[] {
  return texto
    .split(/\r?\n/)
    .map((linea) => linea.trim())
    .filter((linea) => linea !== "");
}

function mismaLista(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((valor, indice) => valor === b[indice]);
}

interface PropsLimite {
  tipo: TipoValor;
  etiqueta: string;
  valor: string;
  onCambio: (valor: string) => void;
}

function CampoLimite({ tipo, etiqueta, valor, onCambio }: PropsLimite) {
  const tipoEntrada = tipo === "fecha" ? "date" : tipo === "hora" ? "time" : "number";
  return (
    <Campo etiqueta={etiqueta}>
      <input
        type={tipoEntrada}
        step={tipo === "entero" ? 1 : tipo === "decimal" ? "any" : undefined}
        value={valor}
        onChange={(evento) => onCambio(evento.target.value)}
        className={`${CLASE_CAMPO} w-full`}
      />
    </Campo>
  );
}

interface Props {
  regla: ReglaValores;
  onCambiar: (regla: ReglaValores) => void;
  onQuitar: () => void;
  /** No es la regla que da el mensaje (la de valores siempre lo es: va primera). */
  mensajeIgnorado: boolean;
}

/** Qué se puede escribir en una columna: una lista de opciones o un límite. */
export default function EditorReglaValores({ regla, onCambiar, onQuitar, mensajeIgnorado }: Props) {
  // Las líneas en blanco se quitan al pasar a la lista, pero al escribir hay que
  // dejarlas: si no, el salto de línea desaparecería al teclearlo.
  const [textoLista, setTextoLista] = useState((regla.valores ?? []).join("\n"));
  useEffect(() => {
    // Una configuración cargada cambia la lista desde fuera.
    setTextoLista((actual) =>
      mismaLista(analizarLista(actual), regla.valores ?? [])
        ? actual
        : (regla.valores ?? []).join("\n"),
    );
  }, [regla.valores]);

  function cambiarTipo(tipo: TipoValor) {
    if (tipo === regla.tipo) return;
    setTextoLista("");
    onCambiar(
      tipo === "lista"
        ? { ...regla, tipo, valores: [], operador: null, valor_1: null, valor_2: null }
        : {
            ...regla,
            tipo,
            valores: null,
            operador: "mayor_o_igual",
            valor_1: "",
            valor_2: null,
          },
    );
  }

  function cambiarOperador(operador: OperadorValor) {
    onCambiar({
      ...regla,
      operador,
      valor_2: operador === "entre" ? (regla.valor_2 ?? "") : null,
    });
  }

  return (
    <div className="space-y-3 rounded-control bg-relleno/50 p-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h4 className="text-sm font-semibold">Regla de valores: qué se puede escribir</h4>
        <Boton
          tono="peligro"
          tamano="compacto"
          aria-label="Quitar regla de valores"
          icono={<Trash2 size={14} />}
          onClick={onQuitar}
        >
          Quitar
        </Boton>
      </div>

      <Campo etiqueta="Tipo de dato">
        <select
          value={regla.tipo}
          onChange={(evento) => cambiarTipo(evento.target.value as TipoValor)}
          className={`${CLASE_CAMPO} w-full`}
        >
          {TIPOS.map((tipo) => (
            <option key={tipo.valor} value={tipo.valor}>
              {tipo.texto}
            </option>
          ))}
        </select>
      </Campo>

      {regla.tipo === "lista" ? (
        <Campo etiqueta="Opciones permitidas (una por línea)">
          <textarea
            rows={4}
            value={textoLista}
            onChange={(evento) => {
              setTextoLista(evento.target.value);
              onCambiar({ ...regla, valores: analizarLista(evento.target.value) });
            }}
            className={`${CLASE_CAMPO} w-full`}
          />
        </Campo>
      ) : (
        <div className="grid gap-3 sm:grid-cols-3">
          <Campo etiqueta="El valor debe ser">
            <select
              value={regla.operador ?? "mayor_o_igual"}
              onChange={(evento) => cambiarOperador(evento.target.value as OperadorValor)}
              className={`${CLASE_CAMPO} w-full`}
            >
              {OPERADORES.map((operador) => (
                <option key={operador.valor} value={operador.valor}>
                  {operador.texto}
                </option>
              ))}
            </select>
          </Campo>
          <CampoLimite
            tipo={regla.tipo}
            etiqueta={regla.operador === "entre" ? "Mínimo" : "Valor"}
            valor={regla.valor_1 ?? ""}
            onCambio={(valor) => onCambiar({ ...regla, valor_1: valor })}
          />
          {regla.operador === "entre" && (
            <CampoLimite
              tipo={regla.tipo}
              etiqueta="Máximo"
              valor={regla.valor_2 ?? ""}
              onCambio={(valor) => onCambiar({ ...regla, valor_2: valor })}
            />
          )}
        </div>
      )}

      <EditorPresentacion
        presentacion={regla.presentacion}
        onCambiar={(presentacion) => onCambiar({ ...regla, presentacion })}
        conColorBloqueada={false}
        mensajeIgnorado={mensajeIgnorado}
      />
    </div>
  );
}
