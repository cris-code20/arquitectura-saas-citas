const { chromium } = require("playwright");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const page = await browser.newPage({
      viewport: { width: 1380, height: 990 },
    });
    page.setDefaultTimeout(12000);
    page.on("dialog", (dialog) => dialog.accept());
    const failures = [];
    page.on("pageerror", (e) => failures.push(e.message));
    page.on("response", (r) => {
      if (r.status() >= 400) failures.push(r.status() + " " + r.url());
    });
    page.on("console", (msg) => {
      if (msg.type() === "error") console.error(msg.text().slice(0, 220));
    });
    await page.route("http://127.0.0.1:8010/**", async (route) =>
      route.continue({
        url: route.request().url().replace(":8010/", ":8011/"),
      }),
    );
    await page.goto("http://127.0.0.1:3000");
    const favicon = page.locator('link[rel="icon"]');
    await favicon.waitFor({ state: "attached" });
    const href = await favicon.getAttribute("href");
    assert.match(href, /^\/icon\.png(?:\?|$)/);
    const iconResponse = await page.request.get(new URL(href, page.url()).href);
    assert.equal(iconResponse.status(), 200);
    assert.match(iconResponse.headers()["content-type"], /^image\/png/);
    assert.equal(
      await page.getByRole("link", { name: "O.moonstd" }).getAttribute("href"),
      "https://www.flaticon.es/autores/omoonstd",
    );
    const profile = (name) =>
      page.getByLabel("Perfil").selectOption({ label: name });
    const button = (name) => page.getByRole("button", { name, exact: true });
    await profile("Superadmin");
    await button("Pagos y anticipos").first().click();
    await page.getByLabel("Banco de origen").fill("Banco de prueba");
    await page.getByLabel("N.º de operación").fill("OP-TEST-01");
    await page.getByLabel("Monto recibido en CLP").fill("10000");
    await button("Confirmar registro").click();
    await page.getByText("Abono ya aplicado", { exact: false }).waitFor();
    await page
      .getByText("Movimiento registrado en la auditoría", { exact: false })
      .waitFor();
    await page.locator("summary").first().click();
    await page.screenshot({ path: "../.local/cobros.png", fullPage: true });
    await page.getByLabel("Monto correcto en CLP").fill("12500");
    await page
      .getByLabel("Motivo de rectificación")
      .fill("Depósito registrado con otro importe");
    await button("Guardar rectificación").click();
    await page.getByText("Abono ya aplicado de $12.500").waitFor();
    await page.locator("summary").first().click();
    await page
      .getByText("Rectifica el registro", { exact: false })
      .first()
      .waitFor();
    await profile("Negocio");
    const agendaIcon = page
      .getByRole("button", { name: "Agenda", exact: true })
      .locator("img");
    await agendaIcon.waitFor({ state: "attached" });
    await page.waitForFunction(() => {
      const icon = document.querySelector("nav .nav-calendar");
      return icon instanceof HTMLImageElement && icon.naturalWidth > 0;
    });
    await button("Mi plan").click();
    await page.getByText("Registro #2", { exact: false }).waitFor();
    await page.getByText("$2.490", { exact: true }).waitFor();
    assert.equal(
      await page.getByText("Banco de prueba", { exact: false }).count(),
      0,
    );
    await page.screenshot({ path: "../.local/mi-plan.png", fullPage: true });
    await profile("Superadmin");
    await button("Pagos y anticipos").first().click();
    await page.locator("summary").first().click();
    await page.getByLabel("Motivo de anulación").fill("Anulación de la prueba");
    await button("Anular último pago").click();
    await page
      .getByText("Anulada por super", { exact: false })
      .first()
      .waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await profile("Negocio");
    await button("Siguiente").click();
    await page.getByText("Persona 21", { exact: false }).waitFor();
    await button("Anterior").click();
    await page.getByLabel("Buscar").fill("Persona 21");
    await page.getByText("Persona 21", { exact: false }).waitFor();
    await button("Limpiar filtros").click();
    await button("Mañana").click();
    await page.getByText("Persona 1 ·", { exact: false }).waitFor();
    await page.getByLabel("Estado").selectOption({ label: "Pendiente" });
    await page.getByText("No hay citas", { exact: false }).waitFor();
    await page.getByLabel("Estado").selectOption({ label: "Confirmada" });
    await page.getByText("Persona 1 ·", { exact: false }).waitFor();
    await page.screenshot({
      path: "../.local/agenda-filtros.png",
      fullPage: true,
    });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await button("Mi plan").click();
    await page.getByText("Registro #2", { exact: false }).waitFor();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await button("Configuración").click();
    await page
      .getByLabel("Selecciona un profesional")
      .selectOption({ index: 1 });
    await page.getByLabel("Nombre del profesional").fill("Profesional prueba");
    await button("Actualizar profesional").click();
    await page.getByText("Configuración guardada", { exact: false }).waitFor();
    await page.getByLabel("Identificador de Cognito").fill("otro");
    await button("Dar acceso").click();
    await button("Revocar").click();
    await button("Revocar").waitFor({ state: "hidden" });
    await profile("Cliente");
    await button("Avisos").click();
    await page.getByLabel("Correo").fill("prueba@example.org");
    await button("Guardar preferencias").click();
    await page.getByText("Preferencias guardadas", { exact: false }).waitFor();
    assert.deepEqual(failures, []);
    console.log("OK registro, anulación, horario, permisos y avisos");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
