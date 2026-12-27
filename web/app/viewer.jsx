import "./results.css";
import { pickFinding } from "./pick";
import { useCallback, useEffect, useState, useRef } from "react";
import {
  PanelLeft,
  Maximize,
  Minimize,
  Keyboard,
  ChevronLeft,
  Undo2,
  Redo2,
  RotateCcw,
  Download,
  Check,
  EyeOff,
} from "lucide-react";
import Plane from "./plane";
import Volume from "./volume";
import { api, date, download } from "./api";

const defaults = {
  width: 400,
  level: 40,
  opacity: 0.25,
  zoom: 1,
  liver: true,
  lesion: true,
  hide: false,
};
import { brush, invert, operation, packed } from "./edit";
function volume(sid, onProgress, signal) {
  return new Promise((resolve, reject) => {
    const worker = new Worker("/portal/ct-worker.js");
    const stop = () => {
      worker.terminate();
      reject(Error("Loading cancelled."));
    };
    signal?.addEventListener("abort", stop, { once: true });
    worker.onerror = () => {
      worker.terminate();
      reject(Error("Cannot load CT. Please retry."));
    };
    worker.onmessage = ({ data }) => {
      if (data.progress !== undefined) {
        onProgress?.(data.progress);
        return;
      }
      if (data.shared) {
        const waiting = new Map();
        let next = 0;
        worker.onmessage = ({ data: { id, plane } }) => {
          waiting.get(id)?.(plane);
          waiting.delete(id);
        };
        data.getPlane = (axis, slice, receive) => {
          const id = ++next;
          waiting.set(id, receive);
          worker.postMessage({ axis, slice, id });
          return () => waiting.delete(id);
        };
        data.release = () => {
          waiting.clear();
          worker.terminate();
        };
      } else worker.terminate();
      signal?.removeEventListener("abort", stop);
      if (data.error) reject(Error(data.error));
      else resolve(data);
    };
    worker.postMessage({ sid });
  });
}
async function layers(sid, n) {
  return new Uint8Array(
    await (
      await api("/studies/" + sid + "/" + n + "/layers", undefined, "GET", true)
    ).arrayBuffer(),
  );
}

function Compare({ sid, settings }) {
  const [data, S] = useState(),
    [pos, P] = useState(),
    [error, E] = useState("");
  useEffect(() => {
    let stop = false,
      current;
    async function load() {
      const [rev] = await api("/studies/" + sid);
      if (!rev) throw Error("Legacy scan unavailable");
      const vol = (current = await volume(sid)),
        mask = await layers(sid, rev.number);
      if (stop) vol.release?.();
      if (!stop) {
        P(rev.findings[0]?.point || vol.dim.map((n) => n >> 1));
        S({ vol, mask, rev });
      }
    }
    load().catch((e) => E(e.message));
    return () => {
      stop = true;
      current?.release?.();
    };
  }, [sid]);
  return data ? (
    <div className="compare">
      <p>
        #{sid} · {data.rev.status} · {data.rev.findings.length} regions ·{" "}
        {data.rev.findings.some((f) => f.ml == null)
          ? "Units unknown"
          : data.rev.findings.reduce((s, f) => s + f.ml, 0).toFixed(3) +
            " mL marked"}
      </p>
      <Plane
        {...data}
        pos={pos}
        setPos={P}
        settings={settings}
        tool="Locate"
        axis={0}
        strokes={[]}
      />
    </div>
  ) : (
    <p>{error || "Loading comparison…"}</p>
  );
}
export default function Viewer({
  demo = null,
  requested = null,
  exporting = false,
  readOnly = false,
  notify,
  sid,
  scans,
  jobs,
  run,
  busy,
  patient,
  close,
}) {
  const scan = scans.find((s) => s.id === sid),
    job = jobs.find((j) => j.scan === sid),
    person = patient(scan.pid);
  const elapsed = useRef(0);
  const [byScore, sortScore] = useState(false);
  const [vol, V] = useState(),
    [mask, L] = useState(),
    [pos, P] = useState(),
    [history, H] = useState(),
    [rev, R] = useState(),
    [notes, N] = useState(""),
    [decisions, D] = useState({}),
    [progress, percent] = useState(0),
    [low, setLow] = useState(-100),
    [high, setHigh] = useState(200),
    [strokes, S] = useState([]),
    [redo, U] = useState([]),
    [tool, T] = useState("Locate"),
    [layer, B] = useState("lesion"),
    [radius, A] = useState(4),
    [settings, F] = useState(defaults),
    [reset, Z] = useState(0),
    [view, G] = useState("Linked"),
    [other, O] = useState(""),
    [focus, I] = useState(null),
    [attempt, retry] = useState(0);
  const [hidden, setHidden] = useState([]);
  const [marks, setMarks] = useState([]),
    [undos, setUndos] = useState([]);
  const [collapsed, collapse] = useState(false),
    [full, fullscreen] = useState(false),
    [meshKey, cacheMesh] = useState(null),
    [cameraReset, resetCamera] = useState(0),
    [reopened, reopen] = useState(false);
  const help = useRef(null);
  const latest = rev && rev.number === history[0].number;
  const locked = latest && rev.status === "Finalized" && !reopened;
  const readonly = readOnly || !latest || locked;
  const revisedSurface = useCallback((signal) => demo.revisedSurface(rev, signal), [demo, rev]);
  const split = view === "Split";
  const showMesh = (split || view === "3D") && !strokes.length && !other;
  useEffect(() => {
    const syncFull = () => fullscreen(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", syncFull);
    return () => {
      document.removeEventListener("fullscreenchange", syncFull);
      if (document.fullscreenElement === document.documentElement)
        document.exitFullscreen().catch(() => {});
    };
  }, []);
  async function toggleFull() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else if (document.fullscreenEnabled)
        await document.documentElement.requestFullscreen();
      else fullscreen((v) => !v);
    } catch {
      notify("Fullscreen unavailable. Try the browser fullscreen command.");
    }
  }
  useEffect(() => {
    if (strokes.length && (split || view === "3D")) G("Axial");
  }, [strokes.length, view, split]);

  const dirty =
    rev &&
    (JSON.stringify(marks) !== JSON.stringify(rev.marks || []) ||
      notes !== rev.notes ||
      strokes.length ||
      rev.findings.some((f) => decisions[f.id] !== f.decision));
  const pending = useRef(Promise.resolve());
  const [sync, setSync] = useState("");
  function persist(values) {
    D(values);
    if (demo) {
      try {
        demo.persist(values);
        setSync("Decisions backed up in this tab");
      } catch (error) { setSync(error.message); }
      return;
    }
    const path = "/studies/" + sid + "/" + rev.number + "/decisions";
    setSync("Saving decisions...");
    pending.current = pending.current
      .then(() => api(path, values, "PUT"))
      .then(() => setSync("Decisions backed up"))
      .catch(() => setSync("Backup failed. Save draft to retry."));
  }
  const leave = () =>
    !dirty ||
    confirm(
      "Decisions are backed up separately. Leave without saving other edits?",
    );
  const change = (k, v) => F((prev) => ({ ...prev, [k]: v }));
  async function select(r, v, loaded) {
    const mask = loaded || (demo ? demo.restore(r) : await layers(sid, r.number));
    L(mask);
    cacheMesh(view === "3D" || split ? sid + "/" + r.number : null);
    reopen(false);
    R(r);
    const url = new URL(location.href);
    if (!demo && (url.searchParams.has("study") || url.searchParams.has("sid"))) {
      url.searchParams.set("revision", String(r.number));
      window.history.replaceState(null, "", url);
    }
    setSync(r.draft ? "Restored decision draft" : "");
    setHidden([]);
    setMarks(r.marks || []);
    setUndos([]);
    S([]);
    U([]);
    N(r.notes);
    D(r.draft || Object.fromEntries(r.findings.map((f) => [f.id, f.decision])));
    P(
      (demo
        ? r.findings.find((f) => f.id === demo.initialCandidate)?.point
        : null) ||
        r.findings[0]?.point ||
        v.dim.map((n) => n >> 1),
    );
    I(demo ? (r.findings.find(f => f.id === demo.initialCandidate)?.id ?? r.findings[0]?.id ?? null) : null);
    T("Locate");
  }
  useEffect(() => {
    let current;
    const ctrl = new AbortController();
    percent(0);
    run(async () => {
      if (demo) {
        const { v, m, r, list } = await demo.load(ctrl.signal, percent);
        if (ctrl.signal.aborted) return;
        H(list);
        V(v);
        await select(r, v, m);
        return;
      }
      const list = await api(
        "/studies/" + sid,
        undefined,
        "GET",
        false,
        ctrl.signal,
      );
      H(list);
      if (!list.length) return;
      const target =
        requested === null
          ? list[0]
          : list.find((row) => row.number === requested);
      if (!target)
        throw Error(
          "Saved revision unavailable. Return to the worklist and reopen this study.",
        );
      const [v, m] = await Promise.all([
        volume(sid, percent, ctrl.signal).then((v) => (current = v)),
        layers(sid, target.number),
      ]);
      V(v);
      await select(target, v, m);
    });
    return () => {
      ctrl.abort();
      current?.release?.();
    };
  }, [sid, attempt, requested]);
  useEffect(() => {
    if (exporting && rev?.number === requested)
      document
        .getElementById("saved-exports")
        ?.scrollIntoView({ block: "nearest" });
  }, [exporting, rev?.number, requested]);
  useEffect(() => {
    if (!dirty) return;
    const here = location.href;
    const guard = (e) => {
      if (!leave()) {
        e.stopImmediatePropagation();
        window.history.pushState(null, "", here);
      }
    };
    window.addEventListener("popstate", guard, true);
    return () => window.removeEventListener("popstate", guard, true);
  }, [dirty]);
  useEffect(() => {
    function warn(e) {
      if (dirty) {
        e.preventDefault();
        e.returnValue = true;
      }
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  useEffect(() => {
    elapsed.current = 0;
    if (!rev || readonly) return;
    const timer = setInterval(() => {
      if (!document.hidden) elapsed.current++;
    }, 1000);
    return () => clearInterval(timer);
  }, [rev, readonly]);
  function save(finalize) {
    if (finalize && !confirm("Finalize this reviewed mask and report?")) return;
    run(async () => {
      if (demo) {
        const list = demo.save(rev, vol, mask, strokes.length > 0, decisions,
          notes, marks, finalize, elapsed.current);
        H(list);
        await select(list[0],vol);
        setSync(finalize ? "Finalized in this tab" : "Draft saved in this tab");
        return;
      }
      await pending.current;
      await api("/studies/" + sid, {
        base: rev.number,
        review_seconds: Math.min(86400, elapsed.current),
        marks,
        strokes: [],
        changes: packed(strokes),
        decisions,
        notes,
        finalize,
      });
      const list = await api("/studies/" + sid);
      H(list);
      await select(list[0], vol);
      notify(finalize ? "Review finalized" : "Review saved");
    });
  }
  const editing = ["Brush", "Erase", "Add lesion"].includes(tool);
  const target = tool === "Add lesion" ? "lesion" : layer;
  const bit = target === "lesion" ? 2 : 1;
  const startStroke = useRef(false);
  function record(edit) {
    if (!edit.delta.length) return;
    I(null);
    invert(mask, [edit]);
    U([]);
    S((s) => [...s, edit]);
  }
  function draw(point, first, axis) {
    if (busy || settings.hide || !settings[target] || readonly) return;
    if (first) startStroke.current = true;
    const edit = brush(
      vol,
      mask,
      axis,
      point,
      radius,
      bit,
      tool !== "Erase",
      startStroke.current,
    );
    if (edit.delta.length) startStroke.current = false;
    record(edit);
  }
  function processSlice(op) {
    if (busy || readonly || settings.hide || !settings[target]) return;
    if (
      op === "Threshold" &&
      (Number(low) > Number(high) || low === "" || high === "")
    )
      return notify("Check the HU range.");
    const axis = Math.max(0, ["Axial", "Coronal", "Sagittal"].indexOf(view));
    run(async () => {
      const edit = await operation(op, vol, mask, axis, pos, bit, +low, +high, demo?.worker);
      if (!edit.delta.length) notify("No changes on this slice.");
      record(edit);
    });
  }
  function undo() {
    let i = strokes.length - 1;
    while (i > 0 && !strokes[i].first) i--;
    const changes = strokes.slice(i);
    invert(mask, changes);
    U((u) => [...u, changes]);
    S(strokes.slice(0, i));
  }
  const small = (f) => (f.long_mm ?? f.diameter ?? Infinity) < 5;
  const ordered = [...(rev?.findings || [])];
  if (byScore)
    ordered.sort((a, b) => (b.model_mean ?? -1) - (a.model_mean ?? -1));
  const tiny = ordered.filter(small);
  function jump(f) {
    if (!f) return;
    P(f.point);
    I(f.id);
    if (view !== "3D") {
      Z((z) => z + 1);
      change("zoom", 1);
    }
    requestAnimationFrame(() =>
      document
        .getElementById("candidate-" + f.id)
        ?.scrollIntoView({ block: "nearest" }),
    );
  }
  function decide(f, value) {
    if (!f || readonly || busy || strokes.length) return;
    setUndos((u) => [...u, [f.id, decisions[f.id]]]);
    I(f.id);
    persist({ ...decisions, [f.id]: value });
  }
  function card(f) {
    const fmt = (v) => (v == null ? "-" : v.toFixed(1));
    return (
      <article
        className={"finding " + (focus === f.id ? "selected" : "")}
        id={"candidate-" + f.id}
        key={f.id}
      >
        {view === "3D" && (
          <button
            style={{ float: "right", width: "auto" }}
            onClick={() =>
              setHidden((ids) =>
                ids.includes(f.id)
                  ? ids.filter((id) => id !== f.id)
                  : [...ids, f.id],
              )
            }
          >
            {hidden.includes(f.id) ? "Show" : "Hide"}
          </button>
        )}
        <button
          aria-pressed={focus === f.id}
          title="Locate finding in the viewer"
          onClick={() => jump(f)}
        >
          C{f.id}
          {f.edited ? " (edited)" : ""} / slices{" "}
          {f.slices?.join("-") || f.point[2] + 1}
        </button>
        <p>
          {f.model_mean != null && (
            <span>
              Model score {f.model_mean.toFixed(3)} / P90{" "}
              {f.model_p90.toFixed(3)} (uncalibrated)
              <br />
            </span>
          )}
          {f.ml == null
            ? f.voxels + " voxels"
            : f.ml.toFixed(f.ml < 1 ? 2 : 1) + " mL"}{" "}
          / {fmt(f.long_mm)} x {fmt(f.short_mm)} mm
        </p>
        <details>
          <summary>Measurements</summary>
          {f.model_mean == null && (
            <p>Model score unavailable for this region.</p>
          )}
          <p>
            3D maximum {fmt(f.max3d_mm)} mm
            <br />
            Equivalent sphere diameter {fmt(f.diameter)} mm
            <br />
            Mean {fmt(f.mean_hu)} HU / SD {fmt(f.sd_hu)} HU
          </p>
          {f.mean_hu == null && (
            <p>Save a new revision for extended measurements.</p>
          )}
        </details>
        <div className="decision">
          {["Pending", "Accepted", "Dismissed"].map((d, i) => (
            <button
              key={d}
              disabled={readonly || busy}
              aria-pressed={decisions[f.id] === d}
              onClick={() => decide(f, d)}
            >
              {["Pending", "Accept", "Dismiss"][i]}
            </button>
          ))}
        </div>
      </article>
    );
  }
  useEffect(() => {
    function key(e) {
      if (
        !rev ||
        busy ||
        e.ctrlKey ||
        e.altKey ||
        e.metaKey ||
        /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)
      )
        return;
      const k = e.key.toLowerCase(),
        list = rev.findings,
        i = list.findIndex((f) => f.id === focus);
      if (help.current?.open || e.ctrlKey || e.altKey || e.metaKey) return;
      if (k === "?" || k === "f" || k === "c") {
        e.preventDefault();
        if (!e.repeat) {
          if (k === "?") help.current.showModal();
          else if (k === "f") toggleFull();
          else collapse((v) => !v);
        }
        return;
      }
      if (k === "escape") {
        G("Linked");
        T("Locate");
        return;
      }
      if (["1", "2", "3"].includes(k)) {
        const [width, level] = [
          [400, 40],
          [150, 60],
          [1000, 200],
        ][+k - 1];
        F((s) => ({ ...s, width, level }));
      }
      if (editing && (k === "[" || k === "]")) {
        A((n) => Math.max(1, Math.min(24, n + (k === "]" ? 1 : -1))));
        return;
      }
      if (strokes.length) return;
      if (k === "]" || k === "[")
        jump(
          list[
            i < 0
              ? k === "]"
                ? 0
                : list.length - 1
              : (i + list.length + (k === "]" ? 1 : -1)) % list.length
          ],
        );
      if (k === "a" || k === "d")
        decide(list[Math.max(i, 0)], k === "a" ? "Accepted" : "Dismissed");
      if (k === "u" && undos.length && !readonly) {
        const [id, d] = undos.at(-1);
        persist({ ...decisions, [id]: d });
        setUndos(undos.slice(0, -1));
        jump(list.find((f) => f.id === id));
      }
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  const common = {
    subject: person.subject,
    marks,
    mark: (m) => {
      if (!readonly && !busy) setMarks((old) => [...old, m]);
    },
    findings: rev?.findings,
    adjust: (values) => F((s) => ({ ...s, ...values })),
    expand: (name) => {
      if (!other) G(view === "Linked" ? name : "Linked");
    },
    vol,
    mask,
    pos,
    setPos: P,
    selected:
      !strokes.length &&
      !settings.hide &&
      settings.lesion &&
      rev?.findings.find((f) => f.id === focus),
    locate: (p) => {
      const f =
        !strokes.length &&
        !settings.hide &&
        settings.lesion &&
        pickFinding(mask, vol.dim, p, rev.findings);
      if (!f) {
        I(null);
        return false;
      }
      jump(f);
      return true;
    },
    settings,
    tool,
    strokes,
    draw,
    reset,
  };

  return (
    <main
      className={
        "viewer results" + (collapsed ? " compact" : "") + (full ? " full" : "")
      }
    >
      <dialog ref={help} aria-label="Viewer shortcuts">
        <h2>Viewer shortcuts</h2>
        <p>
          F - Fullscreen
          <br />C - Toggle controls
          <br />? - Keyboard help
          <br />
          Escape - Return to linked slices
        </p>
        <p>
          1 / 2 / 3 - Window presets
          <br />[ / ] - Previous or next finding, or resize the active brush
          <br />A / D - Accept or dismiss
          <br />U - Undo a decision
        </p>
        <p>
          Use Locate to select a lesion in a slice. Select a finding to center
          it in split view.
        </p>
        <button className="primary" onClick={() => help.current.close()}>
          Close shortcuts
        </button>
      </dialog>
      <header>
        <button onClick={() => leave() && close()}>
          <ChevronLeft />
          {demo?.project ? "GitHub" : demo ? "Home" : "Studies"}
        </button>
        <b>
          {person.subject} · #{sid}
        </b>
        <span>{job?.study || date(scan.date)}</span>
        <div className="spacer" />
        {rev && (
          <>
            <button
              aria-controls="display-controls"
              aria-expanded={!collapsed}
              aria-label="Display controls"
              title="Toggle display controls (C)"
              onClick={() => collapse(!collapsed)}
            >
              <PanelLeft />
            </button>
            <button
              aria-label="Viewer shortcuts"
              title="Viewer shortcuts (?)"
              onClick={() => help.current.showModal()}
            >
              <Keyboard />
            </button>
            <button
              aria-label="Fullscreen"
              aria-pressed={full}
              title="Toggle fullscreen (F)"
              onClick={toggleFull}
            >
              {full ? <Minimize /> : <Maximize />}
            </button>
            {locked && !readOnly && (
              <button className="primary" onClick={() => reopen(true)}>
                Reopen review
              </button>
            )}
          </>
        )}
        {demo && (
          <>
            {rev && <button className="outline" disabled={busy || !!dirty}
              title={dirty ? "Save your draft before downloading" : "Download the current revision"}
              onClick={() => run(() => demo.download("report", demo, rev, vol, mask, job))}>
              <Download /> Download report
            </button>}
            <button className="outline" disabled={busy} onClick={demo.reset}>
              Reset demo
            </button>
            <a className="primary" href={demo.project ? demo.project + "#run-the-full-workspace" : "/portal/sign-in/"}>
              {demo.project ? "Run locally" : "Sign in"}
            </a>
          </>
        )}
        {rev && !readonly && (
          <>
            <button
              className="outline"
              disabled={busy || !dirty}
              onClick={() => save(false)}
            >
              Save draft
            </button>
            <button
              className="primary"
              disabled={busy || !!strokes.length}
              onClick={() => save(true)}
            >
              <Check />
              Finalize review
            </button>
          </>
        )}
        <small>Research only</small>
      </header>
      {history?.length === 0 ? (
        <div className="card">
          <h2>Legacy study</h2>
          <p>
            Source geometry unavailable. Re-upload the CT to use the new review
            tools.
          </p>
          <button
            disabled={readOnly}
            onClick={() =>
              run(() => download("/scans/" + sid + "/visuals", "legacy.npz"))
            }
          >
            Download original arrays
          </button>
          {!readOnly && scan.status === "Finalized" && (
            <button
              onClick={() =>
                run(() => download("/scans/" + sid + "/report", "legacy.pdf"))
              }
            >
              Download PDF
            </button>
          )}
        </div>
      ) : !rev ? (
        <div className="empty">
          {busy ? (
            <div>
              <p role="status">
                Loading {demo ? "TCIA example" : "CT"} and overlays / {progress}
                %
              </p>
              {job?.id && (
                <img
                  style={{ maxHeight: "42vh", margin: "12px auto" }}
                  src={"/jobs/" + job.id + "/thumbnail"}
                  alt="Preview of middle axial slice"
                />
              )}
            </div>
          ) : (
            <button onClick={() => retry(attempt + 1)}>
              Unable to load study. Retry
            </button>
          )}
        </div>
      ) : (
        <div className="desk">
          <aside
            id="display-controls"
            aria-label="Display controls"
            hidden={collapsed}
          >
            {scans.some((s) => s.pid === scan.pid && s.id !== sid) && (
              <>
                <h2>Compare with</h2>
                <p>Compare independent slices</p>
                <select
                  aria-label="Compare with"
                  value={other}
                  onChange={(e) => {
                    O(e.target.value);
                    G("Axial");
                  }}
                >
                  <option value="">Single study</option>
                  {scans
                    .filter((s) => s.pid === scan.pid && s.id !== sid)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        #{s.id} ·{" "}
                        {jobs.find((j) => j.scan === s.id)?.study ||
                          date(s.date)}
                      </option>
                    ))}
                </select>
              </>
            )}
            <h2>Layers</h2>
            {["liver", "lesion"].map((k) => (
              <label key={k} className="row capitalize">
                <input
                  type="checkbox"
                  checked={settings[k]}
                  onChange={() => change(k, !settings[k])}
                />
                <i className={k} />
                {k}
              </label>
            ))}
            <button
              className="outline"
              onClick={() => change("hide", !settings.hide)}
            >
              <EyeOff />
              {settings.hide ? "Show overlays" : "Hide overlays"}
            </button>
            {!readonly && editing && (
              <section className="corrections">
                <h2>Slice corrections</h2>
                <p>
                  {target} / {view === "Linked" ? "Axial" : view}. Operations
                  affect only this slice.
                </p>
                {tool === "Add lesion" && (
                  <p>
                    Paint a separate region. Touching candidates merge on save.
                  </p>
                )}
                {["Fill holes", "Keep largest", "Smooth", "Threshold"].map(
                  (op) => (
                    <button
                      key={op}
                      className="outline"
                      disabled={
                        busy ||
                        !settings[target] ||
                        settings.hide ||
                        (op === "Smooth" && !vol.physical)
                      }
                      onClick={() => processSlice(op)}
                    >
                      {op === "Smooth"
                        ? "Smooth (3 mm)"
                        : op === "Keep largest"
                          ? "Keep largest island"
                          : op}
                    </button>
                  ),
                )}
                <label>
                  Min HU
                  <input
                    type="number"
                    value={low}
                    onChange={(e) => setLow(e.target.value)}
                  />
                </label>
                <label>
                  Max HU
                  <input
                    type="number"
                    value={high}
                    onChange={(e) => setHigh(e.target.value)}
                  />
                </label>
                <p>
                  Threshold removes marked pixels outside the HU range. Use [
                  and ] to resize the brush.
                </p>
              </section>
            )}
            <h2>Display</h2>
            {!vol.physical && (
              <p>
                Spacing units unavailable in this cached scan. Ruler uses grid
                units.
              </p>
            )}
            <select
              aria-label="CT window"
              value={
                ["40,400", "60,150", "200,1000"].includes(
                  settings.level + "," + settings.width,
                )
                  ? settings.level + "," + settings.width
                  : "custom"
              }
              hidden={view === "3D"}
              onChange={(e) => {
                const [level, width] = e.target.value.split(",").map(Number);
                F({ ...settings, level, width });
              }}
            >
              <option value="40,400">Soft tissue</option>
              <option value="60,150">Liver</option>
              <option value="200,1000">Wide</option>
              <option value="custom" disabled>
                Custom
              </option>
            </select>
            <details open={view === "3D"}>
              <summary>Fine adjust</summary>
              {Object.entries(
                view === "3D"
                  ? { opacity: [0, 1, 0.01] }
                  : {
                      opacity: [0, 1, 0.05],
                      zoom: [0.5, 5, 0.1],
                      width: [1, 3000, 1],
                      level: [-1000, 1000, 1],
                    },
              ).map(([k, [min, max, step]]) => (
                <label key={k} className="capitalize">
                  {view === "3D" ? "Liver opacity" : k} · {settings[k]}
                  <input
                    type="range"
                    {...{ min, max, step }}
                    value={settings[k]}
                    onChange={(e) => change(k, +e.target.value)}
                  />
                </label>
              ))}
            </details>
            <button
              onClick={() => {
                F(defaults);
                resetCamera((v) => v + 1);
                Z(reset + 1);
              }}
            >
              <RotateCcw />
              Reset display
            </button>
            <details className="provenance">
              <summary>Run provenance</summary>
              <p>{job?.model || "Model unknown"}</p>
              <p>
                {date(job?.started)}{" "}
                {job?.started &&
                  job?.updated &&
                  Math.round(
                    (Date.parse(job.updated + "Z") -
                      Date.parse(job.started + "Z")) /
                      1000,
                  ) + " s"}
              </p>
              {job?.manifest ? (
                <>
                  <p>SHA-256 {job.manifest}</p>
                  <button
                    onClick={() =>
                      run(() =>
                        demo ? demo.download("manifest", demo, rev, vol, mask, job) : download(
                          "/jobs/" + job.id + "/manifest",
                          "manifest.json",
                        ),
                      )
                    }
                  >
                    Download manifest
                  </button>
                </>
              ) : (
                <p>Legacy run without a manifest</p>
              )}
              {job?.configuration && (
                <details>
                  <summary>Processing settings</summary>
                  {Object.entries(job.configuration).map(([k, v]) => (
                    <p key={k}>
                      {k.replaceAll("_", " ")} = {JSON.stringify(v)}
                    </p>
                  ))}
                </details>
              )}
            </details>
          </aside>
          <section className="black">
            <div className="row tools">
              {(other
                ? ["Axial"]
                : ["Linked", "Axial", "Coronal", "Sagittal", "Split", "3D"]
              ).map((x) => (
                <button
                  key={x}
                  title={
                    ["Split", "3D"].includes(x) && strokes.length
                      ? "Undo or save mask edits before opening 3D"
                      : x === "Split"
                        ? "Axial slice and 3D surface"
                        : x
                  }
                  disabled={["Split", "3D"].includes(x) && !!strokes.length}
                  aria-pressed={view === x}
                  className={view === x ? "on" : ""}
                  onClick={() => {
                    if (["Split", "3D"].includes(x))
                      cacheMesh(sid + "/" + rev.number);
                    G(x);
                    T("Locate");
                  }}
                >
                  {x}
                </button>
              ))}
            </div>
            <div
              className={
                "panes " +
                (split
                  ? "pair split"
                  : other
                    ? "pair"
                    : view === "Linked"
                      ? "linked"
                      : "")
              }
            >
              {["Axial", "Coronal", "Sagittal"].map(
                (x, i) =>
                  (view === "Linked" || (split && i === 0) || view === x) && (
                    <Plane key={x} {...common} axis={i} />
                  ),
              )}
              {meshKey === sid + "/" + rev.number && (
                <div className="meshPane" hidden={!showMesh}>
                  <Volume
                    sample={demo && rev.patch ? revisedSurface : demo?.surface}
                    active={showMesh}
                    key={sid + "-" + rev.number}
                    sid={sid}
                    revision={rev.number}
                    selected={focus}
                    hidden={hidden}
                    point={pos}
                    select={(id) =>
                      id ? jump(rev.findings.find((f) => f.id === id)) : I(null)
                    }
                    spacing={vol.spacing}
                    opacity={settings.opacity}
                    reset={cameraReset}
                    back={() => G("Linked")}
                    liver={settings.liver && !settings.hide}
                    lesion={settings.lesion && !settings.hide}
                  />
                </div>
              )}
              {other && <Compare key={other} sid={other} settings={settings} />}
            </div>
            {view !== "3D" && (
              <div className="row tools">
                {[
                  "Locate",
                  "Pan",
                  "W/L",
                  "Ruler",
                  "ROI",
                  "Brush",
                  "Erase",
                  "Add lesion",
                ].map((x) => (
                  <button
                    disabled={
                      (readonly && ["Ruler", "ROI"].includes(x)) ||
                      (["Brush", "Erase", "Add lesion"].includes(x) &&
                        (readonly || busy || settings.hide))
                    }
                    key={x}
                    title={
                      readonly
                        ? "Editing requires an editable revision and reviewer access"
                        : settings.hide
                          ? "Show overlays to edit"
                          : x
                    }
                    onClick={() => T(x)}
                    className={x === tool ? "on" : ""}
                  >
                    {x}
                  </button>
                ))}
                <button
                  title="Undo"
                  disabled={busy || !strokes.length}
                  onClick={undo}
                >
                  <Undo2 />
                </button>
                <button
                  title="Redo"
                  disabled={busy || !redo.length}
                  onClick={() => {
                    invert(mask, redo.at(-1));
                    S([...strokes, ...redo.at(-1)]);
                    U(redo.slice(0, -1));
                  }}
                >
                  <Redo2 />
                </button>
                {editing && (
                  <>
                    <select
                      aria-label="Edit layer"
                      value={target}
                      disabled={tool === "Add lesion"}
                      onChange={(e) => B(e.target.value)}
                    >
                      <option value="lesion">Lesion</option>
                      <option value="liver">Liver</option>
                    </select>
                    <label>
                      Radius {radius} {vol.physical ? "mm" : "grid units"}
                      <input
                        type="range"
                        min="1"
                        max="24"
                        value={radius}
                        onChange={(e) => A(+e.target.value)}
                      />
                    </label>
                  </>
                )}
              </div>
            )}
          </section>
          <aside>
            {rev.flags?.length > 0 && (
              <div role="alert" className="quality">
                <b>Check segmentation quality</b>
                {rev.flags.map((flag) => (
                  <p key={flag}>{flag}</p>
                ))}
              </div>
            )}
            <h2>Review</h2>
            {demo?.credits}
            {demo && (
              <p>
                Blue shows the liver. Orange marks possible lesions. Select a
                candidate to locate it in all three views. Save a draft to keep edits in this tab. Reset clears all demo revisions.
              </p>
            )}
            {(locked || reopened) && (
              <p>
                Finalized revisions are immutable. Saving a reopened review
                creates a new revision.
              </p>
            )}
            <select
              disabled={!!demo && (busy || history.length < 2)}
              aria-label="Revision"
              value={rev.number}
              onChange={(e) => {
                if (leave())
                  run(() =>
                      select(
                        history.find((r) => r.number === +e.target.value),
                        vol,
                      ),
                    );
              }}
            >
              {history.map((r) => (
                <option key={r.number} value={r.number}>
                  {r.number ? "Revision " + r.number : "Original AI"} ·{" "}
                  {r.status}
                </option>
              ))}
            </select>
            <p>
              {demo ? (
                <a href={demo.project ? demo.project + "#data-and-model-credits" : "/portal/practice/"}>
                  {demo.project ? "Data and model credits" : "Synthetic practice and offline demo"}
                </a>
              ) : (
                date(rev.created)
              )}{" "}
              {rev.number ? demo ? "· Local review" : "· Reviewer " + rev.author : ""}
            </p>
            <small role="status">{sync}</small>
            {rev.metrics?.lesion_dice != null && (
              <details>
                <summary>Agreement with AI</summary>
                <p>
                  Lesion Dice {rev.metrics.lesion_dice.toFixed(3)} / change{" "}
                  {rev.metrics.volume_change_ml?.toFixed(3) ?? "unknown"} mL
                </p>
                <p>
                  Voxels +{rev.metrics.voxels_added} / -
                  {rev.metrics.voxels_removed}
                </p>
                <p>
                  {rev.metrics.candidates_added} new /{" "}
                  {rev.metrics.candidates_dismissed} dismissed
                </p>
                <p>Visible review time {rev.metrics.review_seconds} s</p>
              </details>
            )}
            {ordered.some((f) => f.model_mean != null) && (
              <>
                <label>
                  <input
                    type="checkbox"
                    checked={byScore}
                    onChange={(e) => sortScore(e.target.checked)}
                  />{" "}
                  Highest score first within groups
                </label>
                <p>
                  Mean and 90th percentile of model output. Not cancer risk.
                </p>
              </>
            )}
            <h2>Candidates · {rev.findings.length}</h2>
            <p>[ ] navigate / A accept / D dismiss / U undo</p>
            {strokes.length ? (
              <p>
                {demo
                  ? "Save a draft to recalculate candidates, reset decisions and refresh 3D."
                  : "Save corrections to recalculate candidates and reset decisions."}
              </p>
            ) : (
              <>
                <div className="candidates">
                  {!rev.findings.length && (
                    <p>No marked candidates. Check source slices.</p>
                  )}
                  {ordered.filter((f) => !small(f)).map(card)}
                  {tiny.length > 0 && (
                    <details open={tiny.some((f) => f.id === focus)}>
                      <summary>Small ({tiny.length})</summary>
                      {tiny.map(card)}
                    </details>
                  )}
                </div>
              </>
            )}
            <p>Dismissed candidates stay in history and are excluded from new lesion exports.</p>
            {marks.length > 0 && (
              <button
                disabled={readonly}
                onClick={() => setMarks((m) => m.slice(0, -1))}
              >
                Undo measurement ({marks.length})
              </button>
            )}
            <details>
              <summary>Notes</summary>
              <label>
                Reviewer notes
                <textarea
                  disabled={readonly}
                  maxLength={4000}
                  value={notes}
                  onChange={(e) => N(e.target.value)}
                />
              </label>
            </details>
            {!readOnly && (
              <details id="saved-exports" open={exporting || undefined}>
                <summary>Saved exports</summary>
                <p>
                  <strong>Research only.</strong> The ZIP bundle includes
                  derived CT data. Share only with authorized recipients.
                </p>
                <p>
                  {person.subject} · Study #{sid} · Revision {rev.number}
                </p>
                {dirty && <p>Save changes to export the latest review.</p>}
                {Object.entries({
                  bundle: "Export bundle (includes CT)",
                  ...(rev.metrics?.lesion_dice != null
                    ? { agreement: "Agreement CSV" }
                    : {}),
                  report: "PDF report",
                  liver: "Liver NIfTI",
                  lesion: "Lesion NIfTI",
                  csv: "Candidate CSV",
                  json: "Review JSON",
                  dicom: "Derived CT + DICOM SEG",
                }).map(([k, title]) => (
                  <button
                    disabled={busy || dirty}
                    className="link"
                    key={k}
                    onClick={() =>
                      run(() =>
                        demo ? demo.download(k, demo, rev, vol, mask, job) : download(
                          "/studies/" + sid + "/" + rev.number + "/" + k,
                          person.subject +
                            "_study" +
                            sid +
                            "_rev" +
                            rev.number +
                            "_" +
                            k +
                            "." +
                            ({
                              bundle: "zip",
                              agreement: "csv",
                              report: "pdf",
                              dicom: "zip",
                              liver: "nii.gz",
                              lesion: "nii.gz",
                            }[k] || k),
                        ),
                      )
                    }
                  >
                    <Download />
                    {title}
                  </button>
                ))}
              </details>
            )}
          </aside>
        </div>
      )}
    </main>
  );
}
