import { chromium } from "playwright";
import { audit } from "./audit.mjs";
import assert from "node:assert/strict";
const root = process.env.PORTAL_TEST_ORIGIN || "http://127.0.0.1:3000";
const b = await chromium.launch({ channel: "chrome" });
try {
  const p = await b.newPage();
  p.setDefaultTimeout(5000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  let role = "Reviewer",
    account = null,
    registration = false;
  const reply = (route, json, status = 200) => route.fulfill({ status, json });
  await p.route("**/auth/session", (r) =>
    reply(r, account || {}, account ? 200 : 401),
  );
  await p.route("**/workspace/config", (r) => reply(r, { registration }));
  await p.route("**/auth/logout", (r) => {
    account = null;
    return reply(r, { ok: true });
  });
  await p.route("**/auth/login", (r) => {
    account = { id: 42, doctor_name: "Example" };
    return reply(r, account);
  });
  await p.route("**/patients", (r) =>
    reply(r, [
      { id: account.id, patient_name: "Private Name", patient_code: "CODE" },
    ]),
  );
  await p.route("**/workspace", (r) => {
    if (
      !account ||
      r.request().headers()["x-workspace-account"] !== String(account.id)
    )
      return reply(r, {}, 401);
    return reply(r, {
      role,
      jobs: [],
      scans: [
        {
          id: 24,
          pid: account.id,
          status: "Reviewed",
          candidate_summary: { number: 3, counts: {} },
        },
      ],
    });
  });
  const heading = (text) =>
    p.getByRole("heading", { level: 1, name: text, exact: true }).waitFor();
  await p.goto(root + "/portal/register/");
  await p.getByText(/Registration is disabled/).waitFor();
  assert.equal(await p.locator("form").count(), 0);
  registration = true;
  await p.reload();
  await p.fill("[name=full_name]", "   ");
  await p.fill("[name=email]", "test@example.org");
  await p.fill("#secret", "short");
  await p.click(".proceed");
  await p.locator(".access [role=alert]").waitFor();
  await audit(p, "registration");
  await p.goto(
    root + "/portal/sign-in/?page=overview&next=https://example.com",
  );
  await p.fill("[name=email]", "test@example.org");
  await p.fill("#secret", "test");
  await p.click(".secret button");
  assert.equal(await p.getAttribute("#secret", "type"), "text");
  await p.click(".proceed");
  await heading("Overview");
  assert.equal(p.url(), root + "/portal/?page=overview");
  await p.getByText("Revision 3 exports").waitFor();
  assert(!(await p.innerText("body")).includes("Private Name"));
  await audit(p, "overview");
  await p.click('[aria-label="Dark dashboard theme"]');
  await p.waitForTimeout(250);
  await audit(p, "overview-dark");
  await p.click('[title="Worklist"]');
  await heading("Worklist");
  await p.click(".getting button");
  await p.click("[title=Subjects]");
  await heading("Subjects");
  await p.goBack();
  await heading("Worklist");
  await p.goForward();
  await heading("Subjects");
  await p.goBack();
  await heading("Worklist");
  assert(!(await p.locator(".getting").count()));
  await audit(p, "worklist-dark");
  await p.setViewportSize({ width: 390, height: 844 });
  await audit(p, "worklist-mobile");
  await p.click('[title="Overview"]');
  await audit(p, "overview-mobile");
  await p.click('[title="Sign out"]');
  await p.waitForSelector(".us-site");
  await p.goBack();
  await p.waitForSelector(".access, .us-site");
  assert.equal(await p.locator(".shell").count(), 0);
  await p.goto(root + "/portal/sign-in/?expired=1");
  await p.getByText(/Session expired/).waitFor();
  await audit(p, "access-mobile");
  account = { id: 47, doctor_name: "Viewer" };
  role = "Viewer";
  await p.goto(root + "/portal/?page=upload");
  await heading("Worklist");
  await p.getByText(/Upload requires/).waitFor();
  await p.getByText("SUB-000047").waitFor();
  assert(!(await p.innerText("body")).includes("SUB-000042"));
  await p.click('[title="Overview"]');
  assert.equal(await p.getByText("Revision 3 exports").count(), 0);
  account = null;
  await p.waitForURL(/expired=1/, { timeout: 10000 });
  await p.waitForSelector(".access");
  assert(!(await p.locator(".shell").count()));
  assert.deepEqual(errors, []);
  console.log("Account and navigation checks passed");
} finally {
  await b.close();
}
