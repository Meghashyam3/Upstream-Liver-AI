import { resolve } from "node:path";
import { randomUUID } from "node:crypto";
const key = randomUUID();
const real = process.env.LITS_RAW;
const raw = real ? readFileSync(0) : null;
const size = 512 * 512 * 501;
if (raw) assert.equal(raw.length, 3 * size);
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { chromium } from "playwright";
import { once } from "node:events";
import assert from "node:assert/strict";
const server = createServer(async (req, res) => {
  if (real && req.headers["x-local-test"] !== key)
    return res.writeHead(403).end();
  const url = req.url.split("?")[0];
  res.setHeader("Cross-Origin-Opener-Policy", "same-origin");
  res.setHeader("Cross-Origin-Embedder-Policy", "require-corp");
  if (url.startsWith("/portal/")) {
    const name = url.slice(8) || "index.html";
    if (
      !/^[a-zA-Z0-9_./-]+$/.test(name) ||
      name.includes("..") ||
      name.startsWith("/")
    )
      return res.writeHead(404).end();
    try {
      res.setHeader(
        "Content-Type",
        name.endsWith(".js")
          ? "text/javascript"
          : name.endsWith(".css")
            ? "text/css"
            : "text/html",
      );
      return res.end(
        readFileSync(
          process.env.TEST_BUILD
            ? resolve(process.env.TEST_BUILD, name)
            : new URL("./out/" + name, import.meta.url),
        ),
      );
    } catch {
      return res.writeHead(404).end();
    }
  }
  if (url.endsWith("/ct") || url.endsWith("/layers")) {
    res.setHeader("Cache-Control", "private, no-store");
    const part = Buffer.alloc(512 * 512 * (url.endsWith("/ct") ? 2 : 1));
    res.writeHead(200, {
      "X-Dim": "512,512,501",
      "X-Spacing": "0.77,0.77,1",
      "X-Unit": "mm",
    });
    if (raw)
      return res.end(
        url.endsWith("/ct")
          ? raw.subarray(0, size * 2)
          : raw.subarray(size * 2),
      );
    for (let i = 0; i < 501; i++)
      if (!res.write(part)) await once(res, "drain");
    return res.end();
  }
  res.end(
    JSON.stringify(
      {
        "/auth/session": { id: 1, doctor_name: "Demo" },
        "/patients": [{ id: 1 }],
        "/workspace": {
          role: "Reviewer",
          scans: [{ id: 1, pid: 1, status: "Draft" }],
          jobs: [],
        },
        "/studies/1": [
          {
            number: 0,
            notes: "",
            status: "Draft",
            findings: [],
            flags: ["Synthetic quality check"],
          },
        ],
      }[url] || {},
    ),
  );
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const browser = await chromium.launch({ channel: "chrome" });
try {
  const p = await browser.newPage({ viewport: { width: 1366, height: 768 } });
  if (real)
    await p
      .context()
      .route("**/*", (r) =>
        new URL(r.request().url()).origin ===
        "http://127.0.0.1:" + server.address().port
          ? r.continue({
              headers: { ...r.request().headers(), "x-local-test": key },
            })
          : r.abort(),
      );
  p.setDefaultTimeout(9000);
  await p.addInitScript(() => {
    sessionStorage.doctor = "Demo";
    const original = CanvasRenderingContext2D.prototype.putImageData;
    CanvasRenderingContext2D.prototype.putImageData = function (...args) {
      const result = original.apply(this, args);
      if (this.canvas.getAttribute("aria-label") === "Axial CT") {
        window.firstCT ??= performance.now();
        if (window.strokeStart)
          window.brushMs ??= performance.now() - window.strokeStart;
      }
      return result;
    };
    document.addEventListener(
      "pointerdown",
      (e) => {
        if (e.target.getAttribute?.("aria-label") === "Axial CT")
          window.strokeStart = performance.now();
      },
      true,
    );
  });
  await p.goto("http://127.0.0.1:" + server.address().port + "/portal/");
  const open = p.getByRole("button", { name: "Open", exact: true });
  await open.waitFor();
  const start = await p.evaluate(() => performance.now());
  await open.click();
  const canvas = p.locator('canvas[aria-label="Axial CT"]');
  await canvas.waitFor();
  await p.getByText("Synthetic quality check").waitFor();
  await p.waitForFunction(() => window.firstCT);
  const first = await p.evaluate(() => window.firstCT);
  const ms = Math.round((await p.evaluate(() => performance.now())) - start);
  await p.getByRole("button", { name: "Brush", exact: true }).click();
  await canvas.click({ position: { x: 35, y: 35 } });
  await p.waitForFunction(() => window.brushMs !== undefined);
  const brushMs = await p.evaluate(() => window.brushMs);
  const fps = await canvas.evaluate(async (c) => {
    const t = performance.now();
    for (let i = 0; i < 60; i++) {
      c.dispatchEvent(
        new WheelEvent("wheel", { deltaY: 100, cancelable: true }),
      );
      await new Promise(requestAnimationFrame);
    }
    return Math.round(60000 / (performance.now() - t));
  });
  console.log({
    study: real ? "Volume-10 replay" : "synthetic",
    firstMs: Math.round(first - start),
    brushMs,
    readyMs: ms,
    wheelLoopFps: fps,
    isolated: await p.evaluate(() => crossOriginIsolated),
  });
  assert(ms < 10000);
  assert(first - start < 2000);
  assert(brushMs < 50);
} finally {
  await browser.close();
  server.close();
}
