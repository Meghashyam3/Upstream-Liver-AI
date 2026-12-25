"use client";
import { useEffect, useState } from "react";
import {
  Activity,
  PanelLeft,
  Search,
  UploadCloud,
  Plus,
  Users,
  ScanLine,
  LayoutDashboard,
  LogOut,
  Pencil,
  X,
  FolderOpen,
  ShieldCheck,
} from "lucide-react";
import Access from "./access";
import { Checklist, Overview } from "./overview";
import { api, date, signOut, destination } from "./api";
import Viewer from "./viewer";

import Processing, { live, minutes } from "./processing";
import Upload from "./upload";
const brand = (
  <div className="brand">
    <span>
      <Activity />
    </span>
    <strong>Upstream</strong>
  </div>
);
export default function Home({ publicHome }) {
  return <Access workspace={Dashboard} publicHome={publicHome} />;
}
function Dashboard({ account }) {
  const user = account.doctor_name;
  const key = "upstream.checklist." + account.id;
  const [progress, setProgress] = useState([]);
  const [tips, setTips] = useState(
    () => localStorage.getItem(key) !== "hidden",
  );
  const [dark, setDark] = useState(
    () => localStorage.getItem("upstream.dashboard") === "dark",
  );
  const [requested, request] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [ready, setReady] = useState(false),
    [offline, setOffline] = useState(false),
    [page, G] = useState("Worklist"),
    [allSubjects, T] = useState([]),
    [data, D] = useState({ jobs: [], scans: [] }),
    [busy, B] = useState(false),
    [error, E] = useState(""),
    [notice, N] = useState(""),
    [edit, M] = useState(null),
    [query, Q] = useState(""),
    [filter, H] = useState("All"),
    [pid, I] = useState(""),
    [sid, V] = useState(null),
    [collapsed, C] = useState(false),
    [focusJob, focus] = useState(null);
  useEffect(() => {
    function restore() {
      const q = destination();
      focus(q.get("job"));
      const target = q.get("study") || q.get("sid");
      V(target ? Number(target) : null);
      request(q.has("revision") ? Number(q.get("revision")) : null);
      setExporting(q.get("exports") === "1");
      I(q.has("subject") ? Number(q.get("subject")) : "");
      H(
        ["Draft", "Processing", "Reviewed", "Finalized", "Failed"].find(
          (v) => v.toLowerCase() === q.get("status"),
        ) || "All",
      );
      G(
        ["Upload", "Subjects", "Activity", "Settings", "Help", "Overview"].find(
          (v) => v.toLowerCase() === q.get("page"),
        ) || (q.has("job") ? "Activity" : "Worklist"),
      );
      Q("");
      showArchive(false);
      M(null);
      E("");
      N("");
    }
    restore();
    const back = (e) => {
      if (!e.defaultPrevented) restore();
    };
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);
  async function run(fn) {
    B(true);
    E("");
    try {
      await fn();
    } catch (e) {
      E(
        e.status === 403
          ? "Access denied. " + e.message
          : e instanceof TypeError
            ? "Connection interrupted. Check your network and retry."
            : e.message,
      );
    } finally {
      B(false);
    }
  }
  async function refresh() {
    const [a, b] = await Promise.all([api("/patients"), api("/workspace")]);
    T(
      a.map((p) => ({ ...p, subject: "SUB-" + String(p.id).padStart(6, "0") })),
    );
    D(b);
    setOffline(false);
    setReady(true);
  }
  useEffect(() => {
    if (!user) return;
    let last,
      activeSincePoll = false;
    const activity = () => {
      activeSincePoll = true;
    };
    const events = ["pointerdown", "keydown", "wheel"];
    events.forEach((name) =>
      window.addEventListener(name, activity, { passive: true }),
    );
    async function poll() {
      try {
        const a = await api(
          "/workspace",
          undefined,
          "GET",
          false,
          undefined,
          !activeSincePoll,
        );
        activeSincePoll = false;
        if (
          last?.some(
            (j) => live(j) && a.jobs.some((t) => t.id === j.id && !live(t)),
          )
        )
          N("Analysis updated. Check recent activity.");
        last = a.jobs;
        D(a);
        setOffline(false);
      } catch (e) {
        setOffline(true);
      }
    }
    run(refresh);
    const id = setInterval(poll, 6000);
    return () => {
      clearInterval(id);
      events.forEach((name) => window.removeEventListener(name, activity));
    };
  }, [user]);
  const [archived, showArchive] = useState(false);
  const [events, setEvents] = useState([]);
  const viewer = data.role === "Viewer";
  useEffect(() => {
    if (viewer && page === "Upload") {
      go("Worklist", null, "All", true);
      E("Upload requires reviewer access. You can still browse studies.");
    }
  }, [viewer, page]);
  function archiveButton(kind, id) {
    if (viewer) return null;
    const action = archived ? "restore" : "archive";
    return (
      <>
        <button
          className="link capitalize"
          onClick={() =>
            run(async () => {
              await api("/archive/" + kind + "/" + id + "/" + action, {});
              await refresh();
            })
          }
        >
          {action}
        </button>
        {archived && (
          <button
            onClick={() =>
              run(async () => {
                const label =
                  kind === "patients"
                    ? "subject and all associated studies"
                    : "study and its revisions";
                if (
                  prompt(
                    "Permanently delete this " + label + "? Type DELETE " + id,
                  ) !==
                  "DELETE " + id
                )
                  return;
                await api("/" + kind + "/" + id, undefined, "DELETE");
                await refresh();
              })
            }
          >
            Delete permanently
          </button>
        )}
      </>
    );
  }
  function go(name, subject = null, status = "All", replace = false) {
    focus(null);
    const q = new URLSearchParams({ page: name.toLowerCase() });
    if (subject) q.set("subject", subject);
    if (status !== "All") q.set("status", status.toLowerCase());
    history[replace ? "replaceState" : "pushState"](null, "", "/portal/?" + q);
    showArchive(false);
    G(name);
    I(subject || "");
    Q("");
    H(status);
    E("");
    N("");
    V(null);
    request(null);
    setExporting(false);
  }
  function openStudy(id, revision = null) {
    const q = destination();
    q.set("study", id);
    if (revision !== null) {
      q.set("revision", revision);
      q.set("exports", "1");
    }
    history.pushState(null, "", "/portal/?" + q);
    request(revision);
    setExporting(revision !== null);
    V(id);
  }
  function closeStudy() {
    const q = destination();
    for (const k of ["study", "sid", "revision", "exports"]) q.delete(k);
    if (!q.has("page")) q.set("page", page.toLowerCase());
    history.replaceState(null, "", "/portal/?" + q);
    V(null);
    request(null);
    setExporting(false);
    run(refresh);
  }
  const hidden = (kind, id) =>
    data.archived?.some((a) => a.kind === kind && a.id === id) || false;
  const patients = allSubjects.filter(
    (p) => hidden("patients", p.id) === (page === "Subjects" && archived),
  );
  const scans = data.scans.filter(
    (s) =>
      !hidden("patients", s.pid) &&
      hidden("scans", s.id) === (page === "Worklist" && archived),
  );
  const jobs = data.jobs.filter(
      (j) =>
        !hidden("patients", j.pid) &&
        (!j.scan ||
          hidden("scans", j.scan) === (page === "Worklist" && archived)),
    ),
    active = jobs.filter(live),
    patient = (id) => allSubjects.find((p) => p.id === id) || {},
    matches = (p) =>
      [p.subject, p.patient_code]
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase());
  const nav = [
    ["Worklist", LayoutDashboard],
    ["Overview", ScanLine],
    ["Subjects", Users],

    ["Activity", Activity],
  ];
  const durations = data.jobs
    .filter((j) => j.state === "completed" && j.started && j.updated)
    .map((j) => minutes(j.started, j.updated))
    .filter((v) => Number.isFinite(v) && v > 0)
    .slice(0, 5)
    .sort((a, b) => a - b);
  const n = durations.length,
    median = n
      ? (durations[Math.floor(n / 2)] + durations[Math.floor((n - 1) / 2)]) / 2
      : 0;
  const estimate = n
    ? "Typical CPU time " +
      median.toFixed(1) +
      " min (median of last " +
      n +
      (n === 1 ? " run, excluding queue)." : " runs, excluding queue).")
    : "Timing estimates appear after the first completed run.";
  const entries = [
    ...scans.map((s) => ({ ...s, job: jobs.find((j) => j.scan === s.id) })),
    ...jobs
      .filter((j) => !archived && !j.scan && (live(j) || j.state === "failed"))
      .map((j) => ({
        id: j.id,
        pid: j.pid,
        job: j,
        status: live(j) ? "Processing" : "Failed",
        date: j.created,
      })),
  ];
  const visible = entries.filter(
    (s) =>
      (!pid || s.pid === pid) &&
      (matches(patient(s.pid)) ||
        (s.job?.details?.label || "")
          .toLowerCase()
          .includes(query.toLowerCase())),
  );
  const rows = visible
    .filter((s) => filter === "All" || s.status === filter)
    .sort(
      (a, b) =>
        Number(b.status === "Draft") - Number(a.status === "Draft") ||
        Date.parse(b.date) - Date.parse(a.date),
    );
  function changeFilter(value) {
    H(value);
    const url = new URL(location.href);
    url.searchParams.set("status", value.toLowerCase());
    if (!pid) url.searchParams.delete("subject");
    history.replaceState(null, "", url);
  }
  const flash = (
    <>
      {(error || notice) && (
        <div role="alert" className={"flash " + (error ? "error" : "")}>
          {error || notice}
          <button
            aria-label="Dismiss message"
            onClick={() => {
              E("");
              N("");
            }}
          >
            <X aria-label="Dismiss message" />
          </button>
        </div>
      )}
    </>
  );
  if (!ready)
    return (
      <main className="empty">
        {flash}
        {busy ? (
          "Loading workspace..."
        ) : (
          <button onClick={() => run(refresh)}>Retry loading workspace</button>
        )}
      </main>
    );
  if (sid && scans.some((s) => s.id === sid))
    return (
      <>
        {flash}
        <Viewer
          key={sid + "-" + requested}
          requested={requested}
          exporting={exporting && !viewer}
          notify={N}
          readOnly={viewer}
          {...{ sid, scans, jobs, run, busy, patient }}
          close={closeStudy}
        />
      </>
    );
  return (
    <div
      data-theme={dark ? "dark" : "light"}
      className={"shell " + (collapsed ? "compact" : "")}
    >
      <aside className="side">
        {brand}

        {nav.map(([label, Icon]) => (
          <button
            title={label}
            key={label}
            className={page === label ? "selected" : ""}
            onClick={() => go(label)}
          >
            <Icon />
            <span>{label}</span>
          </button>
        ))}
        <div className="spacer" />
        <button
          title="Help"
          className={page === "Help" ? "selected" : ""}
          onClick={() => go("Help")}
        >
          <ShieldCheck />
          <span>Help</span>
        </button>
        <button
          title="Settings"
          className={page === "Settings" ? "selected" : ""}
          onClick={() => go("Settings")}
        >
          <PanelLeft />
          <span>Settings</span>
        </button>
        <p>Research use only. No clinical decisions.</p>
        <button title="Sign out" onClick={() => run(() => signOut())}>
          <LogOut />
          <span>Sign out</span>
        </button>
      </aside>
      <main>
        <header>
          <button aria-label="Collapse sidebar" onClick={() => C(!collapsed)}>
            <PanelLeft />
          </button>
          <span>Research use only</span>
          <div className="spacer" />
          <button
            aria-label={dark ? "Light dashboard theme" : "Dark dashboard theme"}
            aria-pressed={dark}
            onClick={() => {
              setDark(!dark);
              localStorage.setItem(
                "upstream.dashboard",
                dark ? "light" : "dark",
              );
            }}
          >
            {dark ? "Light" : "Dark"}
          </button>
          <strong>{user}</strong>
          <span className="avatar">{user[0]}</span>
        </header>
        <div className="content">
          {offline && (
            <p role="alert">
              Connection lost. Showing the last available information.
              Reconnecting...
            </p>
          )}
          {flash}
          <div className="row title">
            <div>
              <h1>{page}</h1>
            </div>
            <div className="spacer" />
            {!viewer && page !== "Upload" && (
              <button
                className="primary"
                onClick={() =>
                  page === "Subjects"
                    ? M({
                        patient_name: "Research subject",
                        patient_code: "CT-" + crypto.randomUUID().slice(0, 8),
                      })
                    : go("Upload")
                }
              >
                {page === "Subjects" ? (
                  <>
                    <Plus />
                    Add subject
                  </>
                ) : (
                  <>
                    <UploadCloud />
                    Upload CT
                  </>
                )}
              </button>
            )}
          </div>
          {sid && !scans.some((s) => s.id === sid) && (
            <p role="alert">
              Study unavailable or outside your account.{" "}
              <button onClick={closeStudy}>Return to workspace</button>
            </p>
          )}
          {tips && page === "Worklist" && !archived && !pid && (
            <Checklist
              progress={progress}
              mark={(step) =>
                setProgress((p) =>
                  p.includes(step) ? p.filter((k) => k !== step) : [...p, step],
                )
              }
              go={go}
              viewer={viewer}
              close={() => {
                setTips(false);
                localStorage.setItem(key, "hidden");
              }}
            />
          )}
          {page === "Overview" && (
            <Overview
              {...{ patients, scans, jobs, active, patient, go, viewer }}
              open={openStudy}
            />
          )}
          {page === "Help" && (
            <section className="card">
              <h2>Review a CT study</h2>
              <p>
                Upload a de-identified CT, check its preview, then assign a
                subject. Track processing in Activity. Open a study to review
                candidates against the source slices.
              </p>
              <h2>Model information</h2>
              <p>
                TotalSegmentator 297 locates the liver. TotalSegmentator 591
                looks for lesions within that region. Both run on CPU.
                Small lesions may be missed and healthy tissue may be marked.
              </p>
            </section>
          )}
          {page === "Settings" && (
            <section className="card">
              <h2>
                {user} / {data.role}
              </h2>
              <button
                onClick={() => {
                  localStorage.removeItem(key);
                  setTips(true);
                  go("Worklist");
                }}
              >
                Show getting started
              </button>
              <p>CPU processing / one scan at a time</p>
              <p>{estimate}</p>
              <button onClick={() => go("Activity")}>
                View account activity
              </button>
              <button onClick={() => run(() => signOut())}>Sign out</button>
            </section>
          )}
          {page === "Activity" && (
            <section className="card">
              <h2>
                {page === "Activity" ? "Processing history" : "In progress"}
              </h2>
              {page === "Activity" && (
                <details
                  onToggle={(e) => {
                    if (e.currentTarget.open)
                      run(async () =>
                        setEvents(await api("/workspace/events")),
                      );
                  }}
                >
                  <summary>My activity log · {data.role}</summary>
                  {events.map((e) => (
                    <p key={e.id}>
                      {date(e.created)} · {e.event}
                    </p>
                  ))}
                </details>
              )}
              <Processing
                focus={focusJob}
                {...{
                  jobs,
                  patient,
                  viewer,
                  run,
                  busy,
                  refresh,
                  openStudy,
                  go,
                  estimate,
                  offline,
                }}
              />
            </section>
          )}
          {page === "Upload" && !viewer ? (
            <Upload
              activity={() => go("Activity")}
              estimate={estimate}
              {...{ patients, pid, setPid: I, run, busy }}
              add={() =>
                M({
                  patient_name: "Research subject",
                  patient_code: "CT-" + crypto.randomUUID().slice(0, 8),
                })
              }
              done={(r) => {
                go("Activity");
                if (r.task_id) {
                  focus(r.task_id);
                  const url = new URL(location.href);
                  url.searchParams.set("job", r.task_id);
                  history.replaceState(null, "", url);
                }
                N(
                  r.status === "processing"
                    ? "Analysis submitted. Check the highlighted job below."
                    : "This scan already has a job for this subject. No duplicate was created. Status · " +
                        r.status,
                );
                refresh().catch((e) => E(e.message));
              }}
            />
          ) : (
            ["Subjects", "Worklist"].includes(page) && (
              <section className="card list">
                <div className="row">
                  <h2>
                    {archived
                      ? "Archive"
                      : page === "Subjects"
                        ? "Subject directory"
                        : pid
                          ? patient(pid).subject
                          : "Studies"}
                  </h2>
                  <div className="spacer" />
                  {["Subjects", "Worklist"].includes(page) && (
                    <button
                      className="outline"
                      onClick={() => {
                        showArchive(!archived);
                        Q("");
                        I("");
                        changeFilter("All");
                      }}
                    >
                      {archived ? "Back to active" : "View archive"}
                    </button>
                  )}
                  <label className="search">
                    <Search />
                    <input
                      placeholder="Search subject or code"
                      value={query}
                      onChange={(e) => Q(e.target.value)}
                    />
                  </label>
                </div>
                {page === "Worklist" && (
                  <div className="filters">
                    {[
                      "Draft",
                      "Processing",
                      "Reviewed",
                      "Finalized",
                      "Failed",
                      "All",
                    ].map((v) => (
                      <button
                        key={v}
                        aria-pressed={filter === v}
                        onClick={() => changeFilter(v)}
                      >
                        {v === "Draft" ? "Needs review" : v}{" "}
                        <span>
                          {
                            visible.filter((s) => v === "All" || s.status === v)
                              .length
                          }
                        </span>
                      </button>
                    ))}
                  </div>
                )}
                {page === "Subjects" ? (
                  patients.filter(matches).map((p) => (
                    <div className="row item" key={p.id}>
                      <span className="avatar">{p.subject[0]}</span>
                      <div>
                        <b>{p.subject}</b>
                        <p>Research subject</p>
                      </div>
                      <div className="spacer" />
                      <button
                        onClick={() => {
                          go("Worklist", p.id);
                        }}
                      >
                        History
                      </button>
                      <button
                        disabled={viewer}
                        title="Edit subject"
                        onClick={() => M(p)}
                      >
                        <Pencil />
                      </button>
                      {archiveButton("patients", p.id)}
                    </div>
                  ))
                ) : (
                  <>
                    {rows.length > 0 && (
                      <div className="worktable">
                        <table>
                          <thead>
                            <tr>
                              {[
                                "Subject",
                                "Study",
                                "Acquired",
                                "Status",
                                "Candidates",
                                "Largest",
                                "Updated",
                                "Actions",
                              ].map((k) => (
                                <th key={k}>{k}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {rows.map((s) => {
                              const j = s.job,
                                f = s.candidate_summary,
                                c = f?.counts,
                                pending =
                                  !s.job?.scan && typeof s.id === "string";
                              return (
                                <tr key={s.id}>
                                  <td>
                                    <strong>{patient(s.pid).subject}</strong>
                                  </td>
                                  <td>
                                    {j?.details?.label ||
                                      (pending ? "CT study" : "Study #" + s.id)}
                                    <p>{j?.details?.phase}</p>
                                  </td>
                                  <td>{j?.study || "Unknown"}</td>
                                  <td>
                                    <span className={"pill " + s.status}>
                                      {s.status === "Draft"
                                        ? "Needs review"
                                        : s.status}
                                    </span>
                                  </td>
                                  <td>
                                    {pending
                                      ? j.stage
                                      : !c
                                        ? "Unavailable"
                                        : Object.keys(c).length
                                          ? (c.Accepted || 0) +
                                            " accepted / " +
                                            (c.Pending || 0) +
                                            " pending / " +
                                            (c.Dismissed || 0) +
                                            " dismissed"
                                          : "No candidates"}
                                  </td>
                                  <td>
                                    {f?.largest
                                      ? f.largest.toFixed(1) + " mm"
                                      : "-"}
                                  </td>
                                  <td>
                                    {date(f?.updated || j?.updated || s.date)}
                                  </td>
                                  <td>
                                    <div className="row">
                                      <button
                                        className="link"
                                        onClick={() =>
                                          pending
                                            ? go("Activity")
                                            : openStudy(s.id)
                                        }
                                      >
                                        {pending ? "Activity" : "Open"}
                                      </button>
                                      {!pending && archiveButton("scans", s.id)}
                                    </div>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                )}
                {!(page === "Subjects" ? patients.filter(matches) : rows)
                  .length && (
                  <div className="empty">
                    <FolderOpen />
                    <h2>
                      {page === "Subjects"
                        ? "No matching subjects"
                        : "No matching studies"}
                    </h2>
                    <p>
                      {viewer
                        ? "Clear filters or ask a reviewer to add a study."
                        : "Change the filters or add a new record to begin."}
                    </p>
                  </div>
                )}
              </section>
            )
          )}
        </div>
      </main>
      {edit && (
        <div className="shade">
          <form
            className="card"
            onSubmit={(e) => {
              e.preventDefault();
              const f = Object.fromEntries(new FormData(e.target));
              f.age = f.age ? +f.age : null;
              run(async () => {
                const p = await api(
                  "/patients" + (edit.id ? "/" + edit.id : ""),
                  f,
                  edit.id ? "PUT" : "POST",
                );
                await refresh();
                M(null);
                if (page === "Upload") I(p.id);
              });
            }}
          >
            <div className="row">
              <h2>{edit.id ? "Edit subject" : "Add subject"}</h2>
              <div className="spacer" />
              <button type="button" onClick={() => M(null)}>
                <X />
              </button>
            </div>
            {["patient_code", "patient_name", "age"].map((key, i) => (
              <label key={key}>
                {
                  [
                    "Study code (no names)",
                    "Research alias (no names)",
                    "Age (optional)",
                  ][i]
                }
                <input
                  name={key}
                  required={i !== 2}
                  type={i === 2 ? "number" : "text"}
                  min="0"
                  max="125"
                  defaultValue={edit[key]}
                />
              </label>
            ))}
            <button disabled={busy} className="primary">
              Save subject
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
