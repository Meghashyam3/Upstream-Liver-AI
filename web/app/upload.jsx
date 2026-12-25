import { useState, useRef, useEffect } from "react";
import {
  FileUp,
  FolderOpen,
  ScanLine,
  Check,
  ArrowRight,
  LoaderCircle,
} from "lucide-react";
import { api } from "./api";
import "./intake.css";

function fileError(files, bytes) {
  if (!files.length) return "";
  if (bytes > 768 * 1048576)
    return "Upload exceeds 768 MiB. Choose one smaller CT series.";
  if (!bytes)
    return "The selection is empty. Choose a complete CT volume or series.";
  if (
    files.length > 1 &&
    files.some((f) => /\.(nii(\.gz)?|zip)$/i.test(f.name))
  )
    return "Choose one NIfTI volume or one DICOM ZIP at a time. Only DICOM slices can be selected together.";
  if (
    files.every((f) =>
      /\.(png|jpg|jpeg|pdf|txt|csv|gif|webp|npy|pth|json)$/i.test(f.name),
    )
  )
    return "Choose the original NIfTI volume or DICOM series. Screenshots and documents cannot be analysed.";
  return "";
}
function explain(e, submit) {
  if (e.status === 413)
    return "Upload too large. Choose a single series up to 768 MiB. Compressed data must also fit when expanded.";
  if (e.status === 403)
    return "Access denied. Confirm that your account has upload permission.";
  if (submit && (!e.status || e.status === 503))
    return "Submission could not be confirmed. Check Activity before trying again. If the job failed, use Retry there.";
  if (!e.status)
    return "Inspection interrupted. Check your connection and select Inspect scan again.";
  if (/spacing|orientation|geometry|transform/i.test(e.message))
    return (
      e.message +
      " Re-export the original scan with its spatial information intact."
    );
  if (/unreadable|shape|mixed|missing/i.test(e.message))
    return (
      e.message + " Use a complete 3D CT volume or slices from one acquisition."
    );
  return e.message;
}
export default function Upload({
  patients,
  pid,
  setPid,
  run,
  busy,
  done,
  add,
  estimate,
  activity,
}) {
  const [files, setFiles] = useState([]),
    [confirmed, confirm] = useState(false),
    [preview, show] = useState(null),
    [choices, options] = useState([]),
    [series, pick] = useState(-1),
    [label, setLabel] = useState(""),
    [phase, setPhase] = useState("Unknown"),
    [study, setDate] = useState(""),
    [problem, error] = useState(""),
    [working, work] = useState(false),
    [drag, highlight] = useState(false);
  const warning = useRef(null);
  useEffect(() => {
    if (problem) warning.current?.focus();
  }, [problem]);
  const inFlight = useRef(false),
    mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const bytes = files.reduce((sum, file) => sum + file.size, 0);
  const invalid = fileError(files, bytes);
  const current = choices.find((c) => c.index === series) || choices[0];
  const subject = patients.find((p) => p.id === Number(pid));
  const step = preview
    ? 3
    : choices.length > 1 || (confirmed && files.length && !invalid)
      ? 2
      : 1;
  function choose(list) {
    setFiles(Array.from(list));
    show(null);
    options([]);
    pick(-1);
    confirm(false);
    error("");
    setDate("");
    setLabel("");
    setPhase("Unknown");
  }
  function change(e) {
    if (e.target.files.length) choose(e.target.files);
    e.target.value = "";
  }
  function send() {
    if (
      inFlight.current ||
      busy ||
      invalid ||
      !confirmed ||
      !files.length ||
      (preview && !subject)
    )
      return;
    inFlight.current = true;
    work(true);
    error("");
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    Object.entries({
      patient_id: pid || 0,
      confirmed,
      preview: !preview,
      study,
      series,
      label,
      phase,
    }).forEach(([k, v]) => fd.append(k, v));
    run(async () => {
      try {
        const r = await api("/workspace/upload", fd);
        if (!mounted.current) return;
        if (preview) return done(r);
        options(r.choices || []);
        if (r.image) {
          show(r);
          setDate(r.study || "");
        } else if (!r.choices?.length)
          error("No preview returned. Select the scan again.");
      } catch (e) {
        if (mounted.current) error(explain(e, !!preview));
      } finally {
        inFlight.current = false;
        if (mounted.current) work(false);
      }
    });
  }
  return (
    <div className="intake">
      <ol className="intakePath" aria-label="Upload steps">
        {["Choose files", "Inspect scan", "Assign study"].map((name, i) => (
          <li key={name} aria-current={step === i + 1 ? "step" : undefined}>
            <span>{step > i + 1 ? <Check size={15} /> : i + 1}</span>
            {name}
          </li>
        ))}
      </ol>
      <div className="intakeGrid">
        <div>
          <section className="upload card">
            <fieldset disabled={busy}>
              <h2>Choose CT data</h2>
              <p>
                Use the original CT volume. It contains tissue intensities the
                model needs. A segmentation mask contains only labels.
              </p>
              <label
                className={"drop" + (drag ? " hovering" : "")}
                onDragOver={(e) => {
                  e.preventDefault();
                  highlight(true);
                }}
                onDragLeave={() => highlight(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  highlight(false);
                  if (!busy) choose(e.dataTransfer.files);
                }}
              >
                <FileUp />
                <strong>
                  {files.length
                    ? "Replace selected files"
                    : "Drop files here or browse"}
                </strong>
                <p>
                  NIfTI (.nii or .nii.gz), DICOM slices or a DICOM ZIP · 768 MiB
                  maximum
                </p>
                <input
                  aria-label="Choose CT files"
                  type="file"
                  multiple
                  onChange={change}
                />
              </label>
              <label className="folderPick">
                <FolderOpen size={18} />
                Browse a DICOM folder
                <input
                  aria-label="Choose DICOM folder"
                  type="file"
                  webkitdirectory=""
                  multiple
                  onChange={change}
                />
              </label>
              {!!files.length && (
                <div className="fileSummary">
                  <b>
                    {files.length === 1
                      ? files[0].name
                      : files.length + " files"}{" "}
                    · {bytes < 104858 ? "<0.1" : (bytes / 1048576).toFixed(1)}{" "}
                    MiB
                  </b>
                  <button type="button" onClick={() => choose([])}>
                    Clear
                  </button>
                </div>
              )}
              {files.length === 1 &&
                /^(segmentation|mask|labels?)[_.-]/i.test(files[0].name) && (
                  <p className="advice">
                    This filename suggests a mask. For LiTS, choose
                    volume-10.nii instead of segmentation-10.nii, for example.
                  </p>
                )}
              {invalid && <p role="alert">{invalid}</p>}
              <label className="confirmScan">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => confirm(e.target.checked)}
                />
                I checked for identifying text and confirm these images are
                de-identified or synthetic.
              </label>
              {choices.length > 1 && (
                <label>
                  CT series
                  <select
                    value={series}
                    onChange={(e) => {
                      pick(+e.target.value);
                      show(null);
                      setDate("");
                      error("");
                    }}
                  >
                    <option value="-1">Select one series</option>
                    {choices.map((c) => (
                      <option key={c.index} value={c.index}>
                        Series {c.index + 1} / {c.slices} slices /{" "}
                        {c.thickness || "unknown"} mm
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {!preview && (
                <button
                  className="primary"
                  onClick={send}
                  disabled={
                    !confirmed ||
                    !files.length ||
                    !!invalid ||
                    (choices.length > 1 && series < 0)
                  }
                >
                  {working ? (
                    <>
                      <LoaderCircle className="animate-spin" />
                      Checking scan…
                    </>
                  ) : (
                    <>
                      Inspect scan
                      <ArrowRight size={17} />
                    </>
                  )}
                </button>
              )}
            </fieldset>
          </section>
          {preview && (
            <section className="upload card">
              <fieldset disabled={busy}>
                <h2>Assign study</h2>
                <label>
                  Subject
                  <select
                    value={pid || ""}
                    onChange={(e) => setPid(Number(e.target.value) || "")}
                  >
                    <option value="">Choose subject</option>
                    {patients.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.subject}
                      </option>
                    ))}
                  </select>
                </label>
                <button className="link" onClick={add}>
                  Register subject
                </button>
                <label>
                  Study label (no names)
                  <input
                    value={label}
                    maxLength={64}
                    onChange={(e) => setLabel(e.target.value)}
                  />
                </label>
                <div className="studyFields">
                  <label>
                    Acquired date
                    <input
                      type="date"
                      readOnly={!!(current && preview.study)}
                      value={study}
                      onChange={(e) => setDate(e.target.value)}
                    />
                  </label>
                  <label>
                    Contrast phase
                    <select
                      value={phase}
                      onChange={(e) => setPhase(e.target.value)}
                    >
                      {[
                        "Unknown",
                        "Non-contrast",
                        "Arterial",
                        "Portal venous",
                        "Delayed",
                      ].map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  </label>
                </div>
                <p>
                  {subject
                    ? "Selected subject · " + subject.subject
                    : "Select or register a subject to continue."}
                </p>
                <button
                  className="primary"
                  disabled={!confirmed || !subject}
                  onClick={send}
                >
                  {working ? "Submitting…" : "Start analysis"}
                  <ArrowRight size={17} />
                </button>
              </fieldset>
            </section>
          )}
          {problem && (
            <div className="card" role="alert" tabIndex={-1} ref={warning}>
              {problem}
              {preview && <button onClick={activity}>Check Activity</button>}
            </div>
          )}
        </div>
        <aside>
          <section className="card scanSummary" aria-live="polite">
            <h2>
              <ScanLine size={19} />
              Scan preview
            </h2>
            {!preview ? (
              <p>
                {choices.length > 1
                  ? "Choose a CT series and inspect it to see the middle slice."
                  : "Inspect the scan to check orientation, spacing and coverage before analysis."}
              </p>
            ) : (
              <>
                <img
                  onError={() => {
                    show(null);
                    error(
                      "The preview could not be displayed. Inspect the scan again before starting analysis.",
                    );
                  }}
                  src={"data:image/png;base64," + preview.image}
                  alt="Middle axial slice"
                />
                <dl>
                  {[
                    ["Format", current ? "DICOM CT" : "NIfTI"],
                    ["Dimensions", preview.shape.join(" × ")],
                    ["Orientation", preview.orientation],
                    [
                      "Voxel spacing",
                      preview.spacing.map((v) => v.toFixed(2)).join(" × ") +
                        " " +
                        (preview.unit || "unknown units"),
                    ],
                  ].map(([name, v]) => (
                    <div key={name}>
                      <dt>{name}</dt>
                      <dd>{v}</dd>
                    </div>
                  ))}
                </dl>
                {current && (
                  <p>
                    DICOM headers discarded. {current.tags} possible identifier
                    fields in the first slice.
                  </p>
                )}
                {preview.shape[2] < 100 && (
                  <p className="advice">Short series. Check coverage.</p>
                )}
                {!"SI".includes(preview.orientation[2]) && (
                  <p className="advice">
                    Non-axial series. Verify orientation.
                  </p>
                )}
                {Math.max(
                  preview.spacing[2] *
                    ({ meter: 1000, micron: 0.001, mm: 1 }[preview.unit] || 0),
                  current?.thickness || 0,
                ) >= 4 && (
                  <p className="advice">
                    Thick slices may obscure small candidates.
                  </p>
                )}
              </>
            )}
          </section>
          <section className="card">
            <h2>CPU analysis</h2>
            <p>{estimate}</p>
            <p>
              Wait for submission to finish. Once queued, you can leave this
              page and return to Activity. Keep the processing server running.
            </p>
          </section>
        </aside>
      </div>
    </div>
  );
}
