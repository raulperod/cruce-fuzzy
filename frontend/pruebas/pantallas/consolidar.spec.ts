/** Consolidar: lo ya aplicado se puede descargar aunque se empiecen otras cargas. */

import {
  abrir,
  boton,
  cargar,
  descargar,
  ejemplo,
  enPaso,
  expect,
  seguir,
  test,
} from "../comun";

test("tras cargar más archivos devueltos se descarga la base actualizada", async ({ page }) => {
  await abrir(page, "Consolidar un archivo base");
  await cargar(page, ejemplo("seguimiento_base.xlsx"));
  await seguir(page, "Continuar", "Archivos devueltos");
  await cargar(page, ejemplo("devuelto_juridico.xlsx"));
  await seguir(page, "Continuar", "Columnas");
  await seguir(page, "Calcular los cambios", "Revisar y aplicar");
  await boton(page, /^Aplicar \d+ cambios?$/).click();
  await page.getByRole("dialog").getByRole("button", { name: "Aplicar" }).click();
  await boton(page, "Cargar más archivos devueltos").click();
  await enPaso(page, "Archivos devueltos");

  const { contenido } = await descargar(page, "Descargar la base actualizada");
  const base = contenido.hojas.Seguimiento;
  expect(base).toHaveLength(9);
  // Con lo aplicado, y no la base como se subió.
  expect(base[1].slice(3)).toEqual(["Lic. Ana Beltrán", "Concluido"]);
});
