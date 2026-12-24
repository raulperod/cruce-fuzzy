/** El parecido de cada dato de una pareja, y los que no se pudieron comparar. */
export default function Parecidos({
  nombres,
  valores,
}: {
  /** Cómo se llama cada dato, el principal primero. */
  nombres: string[];
  /** De 0 a 100; nulo, si faltaba en alguna de las dos filas. */
  valores: (number | null)[];
}) {
  return (
    <span className="pie block">
      {nombres.map((nombre, indice) => (
        <span key={nombre} className={valores[indice] === null ? "text-alerta" : undefined}>
          {indice > 0 && <span className="text-tenue"> · </span>}
          {nombre}
          {valores[indice] === null ? ": faltó" : ` ${valores[indice]}`}
        </span>
      ))}
    </span>
  );
}
