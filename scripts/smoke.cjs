const { chromium } = require("playwright");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 990 },
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (msg) => {
      if (msg.type() !== "error" && msg.type() !== "warning") return;
      if (/hydrat|server rendered HTML/i.test(msg.text())) {
        errors.push(msg.text().slice(0, 300));
      } else if (msg.type() === "error") console.log(msg.text().slice(0, 300));
    });
    await page.goto("http://127.0.0.1:3000");
    const button = (name) => page.getByRole("button", { name, exact: true });
    const profile = (name) =>
      page.getByLabel("Perfil").selectOption({ label: name });
    await button("Solicitar reserva").waitFor();
    // Simula una extensión que modifica <html> antes de que React lo hidrate.
    await page.addInitScript(() => {
      const observer = new MutationObserver(() => {
        const root = document.documentElement;
        if (!root) return;
        observer.disconnect();
        root.setAttribute("data-lt-installed", "true");
        root.setAttribute("suppresshydrationwarning", "true");
      });
      observer.observe(document, { childList: true });
    });
    await page.reload();
    await button("Solicitar reserva").waitFor();
    assert.equal(
      await page.locator("html").getAttribute("data-lt-installed"),
      "true",
    );
    assert.deepEqual(errors, []);
    await page.locator(".dates button").nth(1).click();
    await page.locator(".times button").first().click();
    await page.screenshot({ path: "../.local/escritorio.png" });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: "../.local/movil.png", fullPage: true });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    if (process.argv.includes("--flow")) {
      const testName = "Demo " + Date.now();
      await page.getByLabel("Tu nombre").fill(testName);
      await button("Solicitar reserva").click();
      await page.getByText("Solicitud enviada.", { exact: false }).waitFor();
      await profile("Negocio");
      await page
        .locator("article", { hasText: testName })
        .getByText("Confirmar", { exact: true })
        .click();
      await page
        .locator("article", { hasText: testName })
        .getByText("Confirmada", { exact: true })
        .waitFor();
      await profile("Cliente");
      await button("Mis citas").click();
      page.on("dialog", (dialog) => dialog.accept());
      await page
        .locator("article", { hasText: testName })
        .getByText("Cancelar cita")
        .click();
      await page
        .getByRole("status")
        .getByText("Cancelar", { exact: false })
        .or(page.getByRole("status").filter({ hasText: "Cancelada" }))
        .first()
        .waitFor();
      await profile("Superadmin");
      await page.getByText("Suscripciones", { exact: true }).waitFor();
    }
    assert.deepEqual(errors, []);
    console.log("OK");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
