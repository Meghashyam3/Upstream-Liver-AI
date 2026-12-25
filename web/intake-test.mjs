import { chromium } from "playwright";
import assert from "node:assert/strict";
import { audit } from "./audit.mjs";
const root = process.env.PORTAL_TEST_ORIGIN || "http://127.0.0.1:3000";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const p = await browser.newPage({ viewport: { width: 1366, height: 768 } });
  p.setDefaultTimeout(5000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  const id = "a".repeat(32),
    choices = [
      { index: 0, slices: 20, tags: 0 },
      { index: 1, slices: 120, thickness: 2, tags: 1 },
    ];
  let submissions = 0,
    checks = 0;
  const now = Date.now();
  const stamp = (n) => new Date(now + n * 60000).toISOString().slice(0, -1);
  const job = {
    id,
    pid: 1,
    state: "queued",
    stage: "Waiting in queue",
    created: stamp(-1),
    position: 2,
  };
  const old = {
    id: "old",
    pid: 1,
    created: stamp(-15),
    started: stamp(-13),
    updated: stamp(-9),
    state: "completed",
    stage: "Completed",
    scan: 2,
  };
  const send = (r, json, status = 200) => r.fulfill({ json, status });
  await p.route("**/auth/session", (r) =>
    send(r, { id: 1, doctor_name: "Reviewer" }),
  );
  await p.route("**/patients", (r) => send(r, [{ id: 1 }]));
  await p.route("**/workspace", (r) =>
    send(r, {
      role: "Reviewer",
      scans: [{ id: 2, pid: 1, status: "Draft" }],
      jobs: submissions ? [old, job] : [old],
    }),
  );
  await p.route("**/workspace/upload", (r) => {
    const body = r.request().postDataBuffer().toString();
    if (body.includes("segmentation-10.nii"))
      return send(
        r,
        {
          detail:
            "This looks like a label mask. Select the original CT volume.",
        },
        422,
      );
    if (/name="preview"\r\n\r\ntrue/.test(body)) {
      checks++;
      if (checks === 1) return r.abort();
      if (body.includes("series.zip") && !/name="series"\r\n\r\n1/.test(body))
        return send(r, { choices });
      return send(r, {
        choices: body.includes("series.zip") ? choices : [],
        spacing: [1, 1, 2],
        unit: "mm",
        orientation: "RAS",
        shape: [512, 512, 120],
        image:
          "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
      });
    }
    assert.match(body, /name="patient_id"\r\n\r\n1/);
    assert.match(body, /name="confirmed"\r\n\r\ntrue/);
    submissions++;
    return send(r, {
      task_id: id,
      status: submissions === 1 ? "processing" : job.state,
    });
  });
  await p.route("**/jobs/*/*", (r) => {
    const action = r.request().url().split("/").pop();
    if (action === "retry")
      Object.assign(job, {
        state: "running",
        stage: "Detecting lesions in the liver region...",
        started: stamp(-1),
      });
    else if (action === "cancel")
      Object.assign(job, { state: "cancelled", stage: "Cancelled" });
    else throw Error(action);
    return send(r, { ok: true });
  });
  const button = (name) => p.getByRole("button", { name, exact: true });
  const input = p.getByLabel("Choose CT files");
  const file = (name) => ({
    name,
    mimeType: "application/octet-stream",
    buffer: Buffer.from("synthetic"),
  });
  const check = p.getByRole("checkbox");
  const inspect = button("Inspect scan"),
    start = button("Start analysis");
  await p.goto(root + "/portal/?page=upload");
  await input.setInputFiles(file("screen.png"));
  await p.getByText(/Screenshots and documents/).waitFor();
  assert(await inspect.isDisabled());
  await input.setInputFiles(file("segmentation-10.nii"));
  await check.check();
  await inspect.click();
  await p.getByText(/looks like a label mask/).waitFor();
  await input.setInputFiles(file("series.zip"));
  assert(!(await check.isChecked()));
  await check.check();
  await inspect.click();
  await p.getByText(/Inspection interrupted/).waitFor();
  await inspect.click();
  const series = p.locator(".upload select").first();
  await series.waitFor();
  assert(await inspect.isDisabled());
  await series.selectOption("1");
  await inspect.click();
  await p.getByText("DICOM CT", { exact: true }).waitFor();
  assert(await start.isDisabled());
  await p
    .getByRole("combobox", { name: "Subject", exact: true })
    .selectOption("1");
  await p.getByText(/4.0 min/).waitFor();
  await p.locator(".scanSummary img").evaluate((img) => img.decode());
  await audit(p, "series-preview");
  await p.setViewportSize({ width: 390, height: 844 });
  await audit(p, "series-mobile");
  await start.click();
  await p.getByText(/Queue position 2/).waitFor();
  await audit(p, "queue-mobile");
  assert(p.url().includes("job=" + id));
  await p.reload();
  await p.getByText(/Queue position 2/).waitFor();
  assert.equal(submissions, 1);
  Object.assign(job, {
    state: "failed",
    stage: "Worker restarted. Retry from Activity.",
  });
  await button("retry").waitFor({ timeout: 12000 });
  await button("retry").click();
  await p.getByText(/Detecting lesions/).waitFor();
  assert.equal(
    await p.locator(".steps [aria-current]").innerText(),
    "Segment lesions",
  );
  p.on("dialog", (d) => d.accept());
  await button("cancel").click();
  await button("Upload again").click();
  await input.setInputFiles(file("volume.nii.gz"));
  await check.check();
  await inspect.click();
  await start.waitFor();
  assert.equal(
    await p
      .getByRole("combobox", { name: "Subject", exact: true })
      .inputValue(),
    "1",
  );
  Object.assign(job, {
    state: "completed",
    stage: "Completed",
    scan: 2,
    updated: stamp(0),
  });
  await start.click();
  await p.getByText(/No duplicate was created/).waitFor();
  await p.locator(".focused").getByText("Open study").waitFor();
  assert.equal(submissions, 2);
  assert.deepEqual(errors, []);
  console.log(
    "Upload, selection, interruption, queue continuity, cancellation, retry and duplicate handling passed",
  );
} finally {
  await browser.close();
}
