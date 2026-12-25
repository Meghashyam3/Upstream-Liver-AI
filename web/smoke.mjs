import { chromium } from "playwright";
import { execFileSync } from "node:child_process";
import assert from "node:assert/strict";
const { headers, sid } = JSON.parse(
  execFileSync("docker", [
    "exec",
    "upstream-review-backend-1",
    "cat",
    "/tmp/portal-test.json",
  ]),
);
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 920 },
  });
  page.on("pageerror", (e) => console.log("Page error", e.message));
  page.on("console", (m) => {
    if (m.type() === "error") console.log(m.text().slice(0, 200));
  });
  page.setDefaultTimeout(90000);
  await page.addInitScript((t) => {
    sessionStorage.token = t;
    sessionStorage.doctor = "Test reviewer";
  }, headers.Authorization.slice(7));
  await page.goto("http://127.0.0.1:3000/portal/");
  const click = (label) =>
    page.getByRole("button", { name: label, exact: true }).first().click();
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Performance.enable");
  let downloads = 0,
    peak = 0;
  const monitor = setInterval(async () => {
    try {
      const m = await cdp.send("Runtime.getHeapUsage");
      peak = Math.max(peak, m.backingStorageSize + m.usedSize);
    } catch {}
  }, 150);
  monitor.unref();
  page.on("request", (r) => {
    if (r.url().endsWith("/ct")) downloads++;
  });
  for (const id of [sid - 1, sid]) {
    const row = page
      .locator(".line")
      .filter({ hasText: "#" + id })
      .first();
    await row.waitFor();
    await page.screenshot({
      path: process.env.TEMP + "/upstream-overview.png",
    });
    peak = 0;
    const start = Date.now();
    await row.locator("button").first().click();
    await page.locator(".plane canvas").first().waitFor();
    console.log(
      "First view ms",
      Date.now() - start,
      "Scan",
      id,
      "Peak sampled JS and buffers MB",
      peak / 1e6,
      "Heap details",
      await cdp.send("Runtime.getHeapUsage"),
    );
    assert.equal(await page.locator(".plane canvas").count(), 3);
    await page.screenshot({ path: process.env.TEMP + "/upstream-viewer.png" });
    await page.locator(".plane canvas").first().press("ArrowRight");
    if (id === sid - 1) {
      await click("3D");
      await page.waitForFunction(
        () => document.querySelector(".three p")?.innerText !== "Loading 3D…",
      );
      assert.match(
        await page.locator(".three p").innerText(),
        /Drag to rotate/,
      );
      await click("Axial");
      await click("Brush");
      await page.locator(".plane canvas").click();
      await page.getByTitle("Undo").click();
      await page.getByTitle("Redo").click();
      const current = await page
        .locator('[aria-label="Revision"]')
        .inputValue();
      await click("Save draft");
      await page.waitForFunction(
        (v) => document.querySelector('[aria-label="Revision"]').value !== v,
        current,
      );
      await page.locator("textarea").fill("Fixture reviewed");
      page.once("dialog", (d) => d.accept());
      await click("Finalize review");
      await page.waitForFunction(() =>
        document
          .querySelector('[aria-label="Revision"]')
          .selectedOptions[0].text.includes("Reviewed"),
      );
    }
    if (id === sid) {
      await page.getByLabel("Compare with").selectOption(String(sid - 1));
      await page.locator(".compare canvas").waitFor();
      assert.equal(await page.locator(".plane canvas").count(), 2);
    }
    await click("Studies");
  }
  assert.equal(downloads, 3);
  console.log("UI checks passed");
} finally {
  await browser.close();
}
