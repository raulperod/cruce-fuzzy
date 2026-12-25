/** Para `npm run capturas`: las mismas dos instalaciones de las pruebas, tres formas de ver. */
import base from "./playwright.config";

export default {
  ...base,
  testDir: "pruebas/capturas",
  timeout: 90_000,
  use: {
    ...base.use,
    actionTimeout: 30_000, // una página entera tarda en dibujarse
    screenshot: "off" as const,
    trace: "off" as const,
    contextOptions: { reducedMotion: "reduce" as const },
  },
  projects: [
    { name: "escritorio-claro" },
    { name: "escritorio-oscuro", use: { colorScheme: "dark" as const } },
    { name: "celular-claro", use: { viewport: { width: 375, height: 812 } } },
  ],
};
