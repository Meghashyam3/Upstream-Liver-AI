import { useEffect, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { api, date } from "./api";

export const live = (j) =>
  ["running", "queued", "cancelling"].includes(j.state);
export function minutes(start, end) {
  const stamp = (s) =>
    typeof s === "number"
      ? s
      : Date.parse(/Z$|[+-]\d\d:\d\d$/.test(s) ? s : s + "Z");
  return (stamp(end) - stamp(start)) / 60000;
}
const steps = [
  ["Queue", null],
  ["Validate", /validating/i],
  ["Locate liver", /locating|crop/i],
  ["Segment lesions", /detecting/i],
  ["Prepare overlays", /overlay|applying/i],
  ["Report", /generating report/i],
];
function Progress({ job }) {
  const index =
    job.state === "queued"
      ? 0
      : steps.findIndex(([, match]) => match?.test(job.stage));
  if (index < 0) return null;
  return (
    <ol className="steps" aria-label="Processing stages">
      {steps.map(([label], i) => (
        <li
          key={label}
          aria-current={index === i ? "step" : undefined}
          className={i < index ? "passed" : ""}
        >
          {label}
        </li>
      ))}
    </ol>
  );
}
function Timing({ job: j, now }) {
  const end = live(j) ? now : j.updated;
  const queue = minutes(j.created, j.started || end);
  const processing = j.started ? minutes(j.started, end) : null;
  return (
    <p className="jobTime">
      {date(j.created)}
      {j.state === "queued" && j.position > 0 && (
        <b> · Queue position {j.position}</b>
      )}
      {Number.isFinite(queue) && queue >= 0 && (
        <span> · {queue.toFixed(1)} min in queue</span>
      )}
      {Number.isFinite(processing) && processing >= 0 && (
        <span>
          {" "}
          · {processing.toFixed(1)} {live(j) ? "min elapsed" : "min processing"}
        </span>
      )}
    </p>
  );
}
export default function Processing({
  jobs,
  patient,
  viewer,
  run,
  busy,
  refresh,
  openStudy,
  go,
  estimate,
  focus,
  offline,
}) {
  const [now, setNow] = useState(Date.now);
  const running = jobs.filter(live).length;
  useEffect(() => {
    if (!running || offline) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 6000);
    return () => clearInterval(id);
  }, [running, offline]);
  function act(j, a) {
    if (
      a === "delete" &&
      prompt("Type DELETE to permanently remove this job") !== "DELETE"
    )
      return;
    if (
      a === "cancel" &&
      !confirm(
        "Cancel this job? You will need to upload the CT again to restart it.",
      )
    )
      return;
    run(async () => {
      try {
        await api(
          "/jobs/" + j.id + "/" + a,
          a === "delete" ? { confirmation: "DELETE" } : {},
        );
      } finally {
        await refresh();
      }
    });
  }
  return (
    <div className="jobList">
      {running > 0 && (
        <div className="queueNote">
          <b>{running} active · CPU processing</b>
          <p>{estimate}</p>
          <p>
            You can leave this page. Return to Activity to check progress or
            open a finished study.
          </p>
        </div>
      )}
      {!jobs.length && <p>No jobs yet. Submitted scans will appear here.</p>}
      {focus && !jobs.some((j) => j.id === focus) && (
        <p role="status">
          Waiting for job details. If the job stays unavailable, check the
          worklist archive.
        </p>
      )}
      {[...jobs]
        .sort(
          (a, b) =>
            Number(b.id === focus) - Number(a.id === focus) ||
            Number(live(b)) - Number(live(a)),
        )
        .map((j) => (
          <article
            key={j.id}
            className={"jobPanel " + (j.id === focus ? "focused" : "")}
          >
            <div className="jobLine">
              <strong>
                {patient(j.pid).subject}
                {j.details?.label ? " · " + j.details.label : ""}
              </strong>
              <span className={"jobState " + j.state}>
                {live(j) && !offline && (
                  <LoaderCircle size={14} className="animate-spin" />
                )}
                {j.state}
              </span>
            </div>
            <p className="jobStage">{j.stage}</p>
            <Timing job={j} now={now} />
            {live(j) && <Progress job={j} />}
            {j.state === "cancelling" && (
              <p>Waiting for the worker to confirm cancellation.</p>
            )}
            {j.state === "failed" && (
              <p className="advice">
                {viewer
                  ? "Ask a reviewer to retry this scan."
                  : "Retry uses the original upload. Check the worker if the problem continues."}
              </p>
            )}
            {j.state === "cancelled" && (
              <p>
                The cancelled upload was removed. Select the original CT again
                to start a new job.
              </p>
            )}
            <div className="jobActions">
              {j.scan && (
                <button className="primary" onClick={() => openStudy(j.scan)}>
                  Open study
                </button>
              )}
              {!viewer && j.state === "cancelled" && (
                <button className="outline" onClick={() => go("Upload", j.pid)}>
                  Upload again
                </button>
              )}
              {!viewer &&
                (live(j)
                  ? ["cancel"]
                  : j.state === "failed"
                    ? ["retry", "delete"]
                    : j.state === "cancelled"
                      ? ["delete"]
                      : []
                ).map((a) => (
                  <button
                    className="outline capitalize"
                    key={a}
                    disabled={offline || busy || j.state === "cancelling"}
                    onClick={() => act(j, a)}
                  >
                    {a}
                  </button>
                ))}
            </div>
          </article>
        ))}
    </div>
  );
}
