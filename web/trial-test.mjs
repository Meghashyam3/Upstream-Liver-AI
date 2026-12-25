import { audit } from "./audit.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { regions, sample, volume } from "./trial/phantom.js";
import { pathToFileURL } from "node:url";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
const url =
  (process.env.PORTAL_TEST_ORIGIN || "http://127.0.0.1:3000") +
  "/portal/practice/";
for (const [i, r] of regions.entries()) {
  let count = 0;
  const [x, y, z, a, b, c] = r;
  for (let u = x - a; u <= x + a; u++)
    for (let v = y - b; v <= y + b; v++)
      for (let w = z - c; w <= z + c; w++)
        if (sample(u, v, w)[1] === i + 2) count++;
  assert.equal((count / 1000).toFixed(3), volume(r));
}
const browser = await chromium.launch({
  channel: "chrome",
  args: ["--enable-unsafe-swiftshader"],
});
const dir = await mkdtemp(join(tmpdir(), "upstream-trial-"));
try {
  const p = await browser.newPage({ viewport: { width: 1440, height: 920 } });
  const errors = [],
    requests = [];
  p.on("request", (r) => requests.push(r.url()));
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(5000);
  await p.goto(url);
  await p.context().setOffline(true);
  await audit(p, "trial");
  for (const id of [
    "tour",
    "next",
    "back",
    "restart",
    "skip",
    "advanced",
    "three",
    "front",
  ])
    await p.click("#" + id);
  assert(await p.isHidden("#guide"));
  await p.waitForSelector("#stage canvas");
  for (const i of [1, 0]) {
    const [x, y, z] = regions[i];
    const rect = await p.locator("#stage canvas").boundingBox();
    const scale =
      rect.height /
      (2 *
        Math.tan(Math.PI / 9) *
        (290 / Math.min(1, rect.width / rect.height) + y - 95));
    await p
      .locator("#stage canvas")
      .click({
        position: {
          x: rect.width / 2 + (x - 118) * scale,
          y: rect.height / 2 + (z - 76) * scale,
        },
      });
    assert.equal(await p.inputValue("#slice"), String(z + 1));
    assert.equal(await p.inputValue("#x"), String(x));
    assert.equal(await p.inputValue("#y"), String(y));
    const box = await p.locator("#ct").boundingBox();
    await p.click("#ct", { position: { x: 10, y: 10 } });
    assert.equal(await p.getAttribute("#pick" + i, "aria-pressed"), "false");
    await p.click("#ct", {
      position: { x: (box.width * x) / 352, y: (box.height * y) / 256 },
    });
    assert.equal(await p.getAttribute("#pick" + i, "aria-pressed"), "true");
  }
  await p.click("#pick1");
  assert.equal(await p.inputValue("#slice"), "88");
  await p.press("#split", "ArrowLeft");
  assert.equal(await p.inputValue("#split"), "79");
  await p.click("#measure");
  for (const x of [50, 90]) await p.click("#ct", { position: { x, y: 120 } });
  assert.match(await p.innerText("#distance"), /mm/);
  await p.selectOption("#card1 select", "Accepted");
  assert.equal(await p.innerText("#count"), "1 of 2 reviewed");
  await p.click("#reset");
  assert.equal(await p.innerText("#count"), "0 of 2 reviewed");
  for (let i = 0; i < 20; i++) await p.click("#three");
  assert.equal(await p.locator("#stage canvas").count(), 1);
  await p.setViewportSize({ width: 375, height: 815 });
  await audit(p, "trial-mobile");
  const download = p.waitForEvent("download");
  await p.click("#download");
  const file = join(dir, "demo.html");
  await (await download).saveAs(file);
  assert.deepEqual(requests, [url]);
  await p.goto(pathToFileURL(file).href);
  await p.click("#pick1");
  assert.equal(await p.inputValue("#slice"), "88");
  await p.click("#three");
  await p.waitForSelector("#stage canvas");
  await p.addInitScript(() => {
    const get = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (t, ...args) {
      return t.startsWith("webgl") ? null : get.call(this, t, ...args);
    };
  });
  await p.reload();
  await p.click("#three");
  assert(await p.isVisible("#fallback"));
  await p.click("#pick1");
  assert.equal(await p.inputValue("#slice"), "88");
  assert.deepEqual(errors, []);
  console.log("Guided demo checks completed");
} finally {
  await browser.close();
  await rm(dir, { recursive: true, force: true });
}
