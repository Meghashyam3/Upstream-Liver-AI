import { audit } from "./audit.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";
const root = (process.env.PORTAL_TEST_ORIGIN || "http://127.0.0.1:3000") + "/portal/";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  await page.emulateMedia({reducedMotion:"reduce"});
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", r => {
    if (!r.url().startsWith(root) && /^https?:/.test(r.url())) errors.push(r.url());
  });
  page.on("response", r => { if (r.status() >= 400) errors.push(r.url()); });
  for (const path of ["", "why/", "workflow/", "features/", "learn/", "about/", "privacy/", "terms/"]) {
    await page.goto(root + path);
    await page.locator("h1").waitFor();
    for (const width of [1920,1366,768,390]) {
      await page.setViewportSize({width,height:850});
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), path + width);
      if (!path || [1366,390].includes(width)) await audit(page,"public-"+(path.split("/")[0] || "home")+"-"+width);
    }
    if (!path) {
      const menu=page.getByLabel("Open navigation");
      for(let n=0;n<15 && !await menu.evaluate(el=>el===document.activeElement);n++)await page.keyboard.press("Tab");
      assert(await menu.evaluate(el=>el===document.activeElement && getComputedStyle(el).outlineStyle!=="none"));
      await page.keyboard.press("Enter");
      await page.keyboard.press("Escape");
      await page.getByLabel("Open navigation").waitFor();
      const slider = page.locator('input[type=range]').first();
      const start = await slider.inputValue();
      await slider.press("ArrowLeft");
      assert.notEqual(await slider.inputValue(),start);
      const layer = page.locator("button[aria-pressed]").first();
      await layer.click();
      assert.equal(await layer.getAttribute("aria-pressed"),"false");
      await page.getByLabel("Enlarge preview").click();
      await page.locator("dialog[open]").waitFor();
      await page.keyboard.press("Escape");
      await page.locator("dialog[open]").waitFor({state:"hidden"});
    }
    if (path === "learn/") {
      const field = page.getByLabel("Search the guide");
      await field.fill("xyzzy");
      await page.getByText(/No matches/).waitFor();
      await field.fill("overlay");
      await page.getByText(/No matches/).waitFor({state:"hidden"});
    }
  }
  assert.deepEqual(errors,[]);
  console.log("Public routes and interactions checked");
} finally { await browser.close(); }
