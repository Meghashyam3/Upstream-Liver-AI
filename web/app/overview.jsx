import { date } from "./api";
export function Checklist({ close, go, viewer, progress, mark }) {
  return (
    <section className="card getting">
      <div className="row">
        <h2>Getting started</h2>
        <div className="spacer" />
        <button onClick={close}>Dismiss</button>
      </div>
      <ol>
        <li key="demo">
          <input
            type="checkbox"
            aria-label="Mark demo step complete"
            checked={progress.includes("demo")}
            onChange={() => mark("demo")}
          />
          <a href="/portal/trial/" target="_blank" rel="noopener">
            Try the demo ↗
          </a>
          Explore an example.
        </li>
        <li key="subject">
          <input
            type="checkbox"
            aria-label="Mark subject step complete"
            checked={progress.includes("subject")}
            onChange={() => mark("subject")}
          />
          <button onClick={() => go("Subjects")}>Subjects</button>
          {viewer
            ? "Browse available subject codes."
            : "Add a research subject."}
        </li>
        <li key="upload">
          <input
            type="checkbox"
            aria-label="Mark upload step complete"
            checked={progress.includes("upload")}
            onChange={() => mark("upload")}
          />
          {viewer ? (
            <b>Upload</b>
          ) : (
            <button onClick={() => go("Upload")}>Upload a CT</button>
          )}
          {viewer ? "Reviewer access required." : "Use a de-identified scan."}
        </li>
        <li key="review">
          <input
            type="checkbox"
            aria-label="Mark review step complete"
            checked={progress.includes("review")}
            onChange={() => mark("review")}
          />
          <button onClick={() => go("Worklist")}>Review a study</button>Open a
          study to inspect its overlays.
        </li>
        <li key="export">
          <input
            type="checkbox"
            aria-label="Mark export step complete"
            checked={progress.includes("export")}
            onChange={() => mark("export")}
          />
          <button onClick={() => go("Overview")}>Saved exports</button>
          {viewer
            ? "Reviewer access required."
            : "Choose a saved revision to download."}
        </li>
      </ol>
    </section>
  );
}
export function Overview({
  patients,
  scans,
  jobs,
  active,
  patient,
  go,
  open,
  viewer,
}) {
  return (
    <>
      <section className="overviewCounts">
        {[
          [patients.length, "Subjects", "Subjects"],
          [scans.length, "Studies", "Worklist"],
          [
            scans.filter((s) => s.status === "Draft").length,
            "Drafts",
            "Worklist",
            "Draft",
          ],
          [active.length, "In progress", "Activity"],
        ].map(([count, label, page, filter]) => (
          <button key={label} onClick={() => go(page, null, filter)}>
            <strong>{count}</strong>
            {label}
          </button>
        ))}
      </section>
      <div className="overviewGrid">
        <section className="card">
          <h2>Recent studies</h2>
          {!scans.length && (
            <p>
              No active studies yet.{" "}
              {viewer
                ? "A reviewer can add a study."
                : "Add a subject and upload a CT to begin."}
            </p>
          )}
          {scans.slice(0, 5).map((s) => (
            <div className="overviewItem" key={s.id}>
              <button className="link" onClick={() => go("Worklist", s.pid)}>
                {patient(s.pid).subject}
              </button>
              <span>
                Study #{s.id} · {s.status}
              </span>
              <p>{date(s.date)}</p>
              <div className="row">
                <button className="outline" onClick={() => open(s.id)}>
                  Review study
                </button>
                {!viewer && s.candidate_summary?.number != null && (
                  <button
                    className="link"
                    onClick={() => open(s.id, s.candidate_summary.number)}
                  >
                    Revision {s.candidate_summary.number} exports
                  </button>
                )}
              </div>
            </div>
          ))}
          <button className="link" onClick={() => go("Worklist")}>
            View all studies
          </button>
        </section>
        <section className="card">
          <h2>Processing activity</h2>
          {!jobs.length && <p>No processing jobs yet.</p>}
          {jobs.slice(0, 5).map((j) => (
            <div className="overviewItem" key={j.id}>
              <b>
                {patient(j.pid).subject} · {j.state}
              </b>
              <p>
                {j.stage} · {date(j.updated || j.created)}
              </p>
            </div>
          ))}
          <button className="link" onClick={() => go("Activity")}>
            View activity
          </button>
        </section>
      </div>
    </>
  );
}
