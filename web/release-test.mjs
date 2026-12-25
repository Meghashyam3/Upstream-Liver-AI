// Run only against the two local portal builds. All study data is simulated.
import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const fixtures = {
    "/patients": [{ id: 1 }],
    "/auth/session": { id: 1, doctor_name: "Fixture" },
    "/workspace": {
      role: "Reviewer",
      scans: [{ id: 1, pid: 1, status: "Draft" }],
      jobs: [],
    },
    "/studies/1": [
      {
        number: 0,
        status: "Draft",
        notes: "Rollback fixture",
        findings: [{ id: 1, point: [24, 20, 15], ml: 1, decision: "Pending" }],
      },
    ],
  };
  let origin;
  await page.addInitScript(() => {
    sessionStorage.doctor = "Fixture";
    sessionStorage.token = "synthetic";
  });
  await page.context().route("**/*", (r) => {
    const req = r.request(),
      u = new URL(req.url());
    if (u.origin !== origin || req.method() !== "GET") {
      errors.push(req.method() + " " + u.pathname);
      return r.abort();
    }
    if (u.pathname.startsWith("/portal/")) return r.continue();
    if (u.pathname.endsWith("/ct"))
      return r.fulfill({
        headers: { "x-spacing": "1,1,1", "x-dim": "48,48,32", "x-unit": "mm" },
        body: Buffer.alloc(48 * 48 * 32 * 2),
      });
    if (u.pathname.endsWith("/layers")) {
      const body = Buffer.alloc(48 * 48 * 32);
      body[24 + 48 * (20 + 48 * 15)] = 3;
      return r.fulfill({ body });
    }
    return r.fulfill({ json: fixtures[u.pathname] || {} });
  });
  for (const port of [3002, 3000, 3002]) {
    origin = "http://127.0.0.1:" + port;
    for (const route of [
      "/auth/session",
      "/studies/1",
      "/studies/1/0/bundle",
      "/studies/1/0/layers",
    ]) {
      const response = await fetch(origin + route, { redirect: "manual" });
      if (port === 3000 && route === "/auth/session" && response.status === 404)
        continue;
      assert(
        [401, 403].includes(response.status),
        route + " " + response.status,
      );
      assert.match(response.headers.get("cache-control") || "", /no-store/);
    }
    await page.goto(origin + "/portal/");
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await page.locator('canvas[aria-label="Axial CT"]').waitFor();
    assert.equal(
      await page.getByLabel("Revision", { exact: true }).inputValue(),
      "0",
    );
    assert.equal(
      await page.locator("textarea").first().inputValue(),
      "Rollback fixture",
    );
    await page.locator("#candidate-1").waitFor();
    assert.deepEqual(errors, []);
    console.log("Reopened saved fixture on", port);
  }
} finally {
  await browser.close();
}
