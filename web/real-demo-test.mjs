import { chromium } from "playwright";
import assert from "node:assert/strict";
const origin = process.env.PORTAL_TEST_ORIGIN || "http://127.0.0.1:3002";
const browser = await chromium.launch({
  channel: "chrome",
  args: ["--enable-unsafe-swiftshader"],
});
try {
  const p = await browser.newPage({ viewport: { width: 1500, height: 800 } });
  const errors = [];
  p.on("pageerror", (e) => {
    errors.push(e.message);
    console.error(e.message);
  });
  p.on("response", (r) => {
    if (r.status() >= 400) console.error(r.status(), r.url());
  });
  await p.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (
      u.origin === origin &&
      r.request().method() === "GET" &&
      /^\/(portal\/|local-example\/)/.test(u.pathname)
    )
      return r.continue();
    errors.push(u.pathname);
    return r.abort();
  });
  p.setDefaultTimeout(20000);
  await p.goto(origin + "/portal/trial/");
  await p.locator("#candidate-1").waitFor();
  assert.equal(await p.locator(".plane canvas").count(), 3);
  await p.getByText(/120\/240/).waitFor();
  if (process.env.SNAPSHOTS)
    await p.screenshot({ path: process.env.TEMP + "/realcase.png" });
  await p.locator("#candidate-1 button").first().click();
  await p.getByText(/190\/240/).waitFor();
  await p.getByText("Scan credits and license").click();
  await p.getByRole("link", { name: "CC BY 4.0" }).waitFor();
  await p.getByText("Scan credits and license").click();
  await p.keyboard.press("a");
  await p.getByText(/Practice only/).waitFor();
  const button = (name) => p.getByRole("button", { name, exact: true });
  await button("Hide overlays").click();
  await button("Show overlays").click();
  await button("Split").click();
  await button("Superior").click();
  await button("Linked").click();
  assert.equal(await button("Finalize review").count(), 0);
  assert.deepEqual(errors, []);
  console.log(
    "Linked CT, candidate navigation, local decisions, overlays, split and 3D passed",
  );
} finally {
  await browser.close();
}
