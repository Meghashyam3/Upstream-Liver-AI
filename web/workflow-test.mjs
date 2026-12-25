import {audit} from './audit.mjs';
import { chromium } from "playwright";
import assert from "node:assert/strict";
const origin = process.env.PORTAL_TEST_ORIGIN || "http://127.0.0.1:3000";
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const login=await browser.newPage()
  await login.goto(origin+"/portal/")
  if(await login.locator(".us-site").count()) await login.goto(origin+"/portal/sign-in/")
  await login.getByRole("button",{name:"Sign in",exact:true}).waitFor({timeout:5000})
  await audit(login,"signin")
  await login.close()
  const p = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  p.setDefaultTimeout(5000);
  const errors = [];
  p.on("pageerror", (e) => {
    errors.push(e.message);
    console.error(e.message);
  });
  await p.addInitScript(() => {
    sessionStorage.token = "synthetic";
    sessionStorage.doctor = "Demo";
  });
  const job = {
    id: "test",
    pid: 1,
    state: "running",
    stage: "Locating liver",
    started: "2026-12-01T12:00:00",
    created: "2026-12-01T12:00:00",
  };
  await p.route("**/auth/session", r=>r.fulfill({json:{id:1,doctor_name:"Demo"}}));
  await p.route("**/patients", (r) =>
    r.fulfill({ json: [{ id: 1, patient_code: "demo" }] }),
  );
  await p.route("**/workspace", (r) =>
    r.fulfill({
      json: {
        role: "Reviewer",
        jobs: [job],
        scans: [
          {
            id: 1,
            pid: 1,
            status: "Draft",
            candidate_summary: { counts: { Dismissed: 2 } },
          },
        ],
      },
    }),
  );
  await p.route("**/workspace/upload", (r) =>
    r.fulfill({
      json: {
        shape: [16, 16, 8],
        unit: "mm",
        spacing: [1, 1, 4],
        choices: [],
        orientation: "RAS",
        image: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
      },
    }),
  );
  await p.goto(origin+"/studies?example=1");
  await p.getByText("0 accepted / 0 pending / 2 dismissed").waitFor();
  assert(p.url().includes("example=1"));
 await audit(p,"worklist");
  await p.getByRole("button", { name: /Processing 1/ }).click();
  assert(p.url().includes("status=processing"));
  await p.getByText("Locating liver").waitFor();
 await audit(p,"processing");
  await p.getByRole("button", { name: "Upload CT" }).click();
  await p
    .locator("input[type=file]")
    .first()
    .setInputFiles({
      name: "test.nii",
      mimeType: "application/octet-stream",
      buffer: Buffer.from("synthetic"),
    });
  await p.getByRole("checkbox").check();
  await p.getByRole("button",{name:"Inspect scan"}).click();
  await p.getByText(/Thick slices/).waitFor();
 await audit(p,"upload");
  await p
    .getByRole("button", { name: "Activity", exact: true })
    .first()
    .click();
  await p.getByText(/min elapsed/).waitFor();
 await audit(p,"activity");
  for (const tab of ["Subjects","Help","Settings"]){
    await p.getByRole("button",{name:tab,exact:true}).first().click()
    await audit(p,tab)
  }
  assert.deepEqual(errors, []);
  console.log("Workflow passed");
} finally {
  await browser.close();
}
