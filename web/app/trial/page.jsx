"use client";
import { useEffect, useState } from "react";
import { review } from "./review";
import Viewer from "../viewer";

const standalone = process.env.NEXT_PUBLIC_DEMO_ONLY === "1";
const project = "https://github.com/Meghashyam3/Upstream-Liver-AI";

async function asset(name, signal) {
  const response = await fetch(
    (standalone ? "./crlm-1072/" : "/portal/crlm-1072/") +
      name +
      (name === "info" ? ".json" : ".bin"),
    {
      signal,
      credentials: "omit",
      cache: "no-store",
      redirect: "error",
    },
  );
  if (!response.ok) throw Error("Example unavailable");
  return name === "info"
    ? response
    : new Response(response.body.pipeThrough(new DecompressionStream("gzip")));
}
const demo = {
  project: standalone ? project : null,
  ...review,
  root: standalone ? "./" : "/portal/",
  worker: standalone ? "./edit-worker.js" : "/portal/edit-worker.js",
  initialCandidate: 2,
  credits: (
    <details>
      <summary>Scan credits and license</summary>
      <p>
        In the original AI revision, C2 overlaps the annotated tumor. C1 has no
        matching tumor annotation. Both marks are model predictions.
      </p>
      <p>
        CRLM-CT-1072. Simpson, A. L., Peoples, J., Creasy, J. M., Fichtinger,
        G., Gangai, N., Lasso, A., Keshava Murthy, K. N., Shia, J., D'Angelica,
        M. I., &amp; Do, R. K. G. (2023). Preoperative CT and Survival Data for
        Patients Undergoing Resection of Colorectal Liver Metastases
        (Colorectal-Liver-Metastases) (Version 2) [Data set]. The Cancer Imaging
        Archive.{" "}
        <a href="https://doi.org/10.7937/QXK2-QG03">
          https://doi.org/10.7937/QXK2-QG03
        </a>
      </p>
      <p>
        <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.
        Upstream converted and reoriented the CT and generated prediction
        overlays, measurements and 3D surfaces.
      </p>
    </details>
  ),
  surface: (signal) => asset("surfaces", signal),
  async load(signal, progress) {
    const { dim, spacing, physical, findings } = await (
      await asset("info", signal)
    ).json();
    if (dim.join(",") !== "512,512,240" || !Array.isArray(findings))
      throw Error("Unexpected example");
    const size = dim.reduce((a, b) => a * b);
    let loaded = 0;
    async function read(name, n) {
      const reader = (await asset(name, signal)).body.getReader();
      const dest = new Uint8Array(n);
      let offset = 0;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        dest.set(value, offset);
        offset += value.length;
        loaded += value.length;
        progress(Math.floor((100 * loaded) / (3 * size)));
      }
      if (offset !== n) throw Error("Incomplete example");
      return dest;
    }
    const [pixels, m] = await Promise.all([
      read("ct", 2 * size),
      read("layers", size),
    ]);
    const list = review.init(m, findings, { dim, spacing });
    return {
      list,
      v: { dim, spacing, physical, ct: new Int16Array(pixels.buffer) },
      m: review.restore(list[0]),
      r: list[0],
    };
  },
};
export default function Trial() {
  const [busy, setBusy] = useState(true),
    [failed, fail] = useState(false);
  useEffect(() => {
    document.title = "TCIA CT results demo | Upstream";
  }, []);
  async function run(work) {
    setBusy(true);
    try {
      await work();
    } catch (error) {
      if (error.name !== "AbortError") {
        if (
          error.message === "Example unavailable" ||
          !document.querySelector(".desk")
        )
          fail(true);
        else
          window.alert(error.message || "Unable to complete this demo action.");
      }
    } finally {
      setBusy(false);
    }
  }
  if (failed)
    return (
      <main className="card">
        <h1>CT example unavailable</h1>
        <p>The saved TCIA scan could not load on this server.</p>
        <button onClick={() => location.reload()}>Retry</button>{" "}
        {!standalone && <a href="/portal/practice/">Open synthetic practice</a>}{" "}
        <a href={demo.project || "/portal/"}>
          {standalone ? "GitHub" : "Home"}
        </a>
      </main>
    );
  return (
    <Viewer
      demo={demo}
      sid={1072}
      scans={[{ id: 1072, pid: 0 }]}
      jobs={[
        {
          scan: 1072,
          study: "Saved AI results",
          model: demo.manifest.model,
          configuration: demo.manifest.settings,
          manifest:
            "5a45e364f6e092b5d5502fa3c14157a4da7f5930c712be0e599084449dad9cba",
          started: demo.manifest.started_utc.slice(0, -1),
          updated: new Date(
            Date.parse(demo.manifest.started_utc) +
              1000 * demo.manifest.processing_seconds,
          )
            .toISOString()
            .slice(0, -1),
        },
      ]}
      patient={() => ({ subject: "CRLM-CT" })}
      busy={busy}
      run={run}
      notify={(message) => window.alert(message)}
      close={() => location.assign(demo.project || "/portal/")}
    />
  );
}
