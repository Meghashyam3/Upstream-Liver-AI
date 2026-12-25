import { useEffect, useRef, useState } from "react";
const planes = [
  [0, 1, 2, "Axial", "R", "L", "A", "P"],
  [0, 2, 1, "Coronal", "R", "L", "S", "I"],
  [1, 2, 0, "Sagittal", "A", "P", "S", "I"],
];
export default function Plane({
  vol,
  mask,
  pos,
  setPos,
  selected,
  locate,
  axis,
  settings,
  tool,
  strokes,
  draw,
  reset,
  adjust,
  subject,
  marks = [],
  mark,
  findings = [],
  expand,
}) {
  const [hover, setHover] = useState(null),
    [draft, setDraft] = useState(null),
    [cine, play] = useState(false);
  const ref = useRef(),
    drag = useRef(),
    [pan, P] = useState([0, 0]);
  const [a, b, c, name, left, right, top, bottom] = planes[axis],
    { dim: d, spacing: s, ct } = vol;
  const w = d[a],
    h = d[b],
    stride = [1, d[0], d[0] * d[1]],
    // RAS data: R at screen left for axial/coronal, A at left for sagittal.
    idx = (i, n) => n - 1 - i;
  const [section, setSection] = useState(null);
  const slice = pos[c];
  useEffect(
    () =>
      vol.getPlane?.(axis, slice, (pixels) =>
        setSection({ axis, slice, pixels, vol }),
      ),
    [vol, axis, slice],
  );
  const { level, width, opacity, liver, lesion, zoom, hide } = settings;
  function slide(v) {
    const p = [...pos];
    p[c] = Math.max(0, Math.min(d[c] - 1, v));
    setPos(p);
  }
  useEffect(() => {
    P([0, 0]);
  }, [reset]);
  useEffect(() => {
    if (
      vol.getPlane &&
      (!section ||
        section.axis !== axis ||
        section.slice !== slice ||
        section.vol !== vol)
    )
      return;
    const canvas = ref.current,
      ctx = canvas.getContext("2d"),
      image = ctx.createImageData(w, h),
      out = image.data;
    for (let j = 0; j < h; j++)
      for (let i = 0; i < w; i++) {
        const x = idx(i, w),
          y = h - 1 - j,
          index = x * stride[a] + y * stride[b] + pos[c] * stride[c],
          at = 4 * (j * w + i);
        const v = Math.max(
            0,
            Math.min(
              255,
              255 *
                (((vol.getPlane ? section.pixels[x + y * w] : ct[index]) -
                  level) /
                  width +
                  0.5),
            ),
          ),
          bits = mask[index];
        const amber = lesion && bits & 2,
          alpha = !hide && (amber || (liver && bits & 1)) ? opacity : 0,
          base = v * (1 - alpha);
        out[at] = base + alpha * (amber ? 255 : 48);
        out[at + 1] = base + alpha * (amber ? 177 : 143);
        out[at + 2] = base + alpha * (amber ? 37 : 255);
        out[at + 3] = 255;
      }
    ctx.putImageData(image, 0, 0);
    ctx.strokeStyle = "#7de5d7bb";
    ctx.lineWidth = 0.8;
    const x = idx(pos[a], w) + 0.5,
      y = h - pos[b] - 0.5;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, h);
    ctx.moveTo(0, y);
    ctx.lineTo(w, y);
    ctx.stroke();
    if (selected && selected.point[c] === slice) {
      ctx.save();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = Math.max(1, w / 300);
      ctx.beginPath();
      ctx.arc(
        w - 0.5 - selected.point[a],
        h - 0.5 - selected.point[b],
        Math.max(4, w / 40),
        0,
        Math.PI * 2,
      );
      ctx.stroke();
      ctx.restore();
    }
    ctx.strokeStyle = "#f8e68b";
    ctx.fillStyle = "#fff";
    ctx.font = Math.max(10, w / 38) + "px sans-serif";
    const sa = s[a],
      sb = s[b];
    const bar = w * sa > 100 ? 50 : 10;
    ctx.beginPath();
    ctx.moveTo(w * 0.05, h * 0.89);
    ctx.lineTo(w * 0.05 + bar / sa, h * 0.89);
    ctx.stroke();
    ctx.fillText(bar + (vol.physical ? " mm" : " units"), w * 0.05, h * 0.88);
    for (const m of [...marks, draft]) {
      if (!m || m.axis !== axis || m.start[c] !== pos[c]) continue;
      const u = w - 0.5 - m.start[a],
        v = h - 0.5 - m.start[b];
      const r = Math.hypot(
        (m.start[a] - m.end[a]) * sa,
        (m.start[b] - m.end[b]) * sb,
      );
      let label = r.toFixed(1) + (vol.physical ? " mm" : " units");
      ctx.beginPath();
      if (m.kind === "Ruler") {
        ctx.moveTo(u, v);
        ctx.lineTo(w - 0.5 - m.end[a], h - 0.5 - m.end[b]);
      } else {
        ctx.ellipse(u, v, r / sa, r / sb, 0, 0, Math.PI * 2);
        let sum = 0,
          n = 0;
        for (
          let j = Math.max(0, Math.ceil(m.start[b] - r / sb));
          j <= Math.min(h - 1, m.start[b] + r / sb);
          j++
        )
          for (
            let i = Math.max(0, Math.ceil(m.start[a] - r / sa));
            i <= Math.min(w - 1, m.start[a] + r / sa);
            i++
          )
            if (
              ((i - m.start[a]) * sa) ** 2 + ((j - m.start[b]) * sb) ** 2 <=
              r * r
            ) {
              n++;
              sum += ct[i * stride[a] + j * stride[b] + pos[c] * stride[c]];
            }
        label = (sum / n).toFixed(1) + " HU";
      }
      ctx.stroke();
      ctx.fillText(
        label,
        Math.max(2, Math.min(u, w - ctx.measureText(label).width - 2)),
        Math.max(18, v - 6),
      );
    }
  }, [
    vol,
    mask,
    pos,
    axis,
    settings,
    strokes,
    marks,
    draft,
    section,
    slice,
    selected,
  ]);
  useEffect(() => {
    if (!cine) return;
    const timer = setInterval(
      () => setPos((p) => p.map((v, i) => (i === c ? (v + 1) % d[c] : v))),
      150,
    );
    return () => clearInterval(timer);
  }, [cine, c, setPos, d]);
  useEffect(() => {
    const el = ref.current;
    function wheel(e) {
      e.preventDefault();
      if (e.ctrlKey && adjust)
        adjust({
          zoom: Math.min(
            5,
            Math.max(0.5, +(zoom - Math.sign(e.deltaY) * 0.1).toFixed(1)),
          ),
        });
      else slide(pos[c] + Math.sign(e.deltaY));
    }
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  });
  function pointer(e, first) {
    if (first) {
      play(false);
      drag.current = [e.clientX - pan[0], e.clientY - pan[1]];
      if ((tool === "W/L" || e.button === 1) && adjust)
        drag.current.wl = [e.clientX, e.clientY, width, level];
      e.currentTarget.setPointerCapture(e.pointerId);
    }
    if (drag.current?.wl) {
      const [x, y, w0, l0] = drag.current.wl;
      adjust({
        width: Math.max(
          1,
          Math.min(3000, Math.round(w0 + 2 * (e.clientX - x))),
        ),
        level: Math.max(-1000, Math.min(1000, Math.round(l0 + y - e.clientY))),
      });
      return;
    }
    if (drag.current && tool === "Pan") {
      P([e.clientX - drag.current[0], e.clientY - drag.current[1]]);
      return;
    }
    const bounds = ref.current.getBoundingClientRect(),
      p = [...pos];
    p[a] = idx(Math.floor(((e.clientX - bounds.left) * w) / bounds.width), w);
    p[b] = h - 1 - Math.floor(((e.clientY - bounds.top) * h) / bounds.height);
    if (p.some((v, i) => v < 0 || v >= d[i])) return;
    setHover(p);
    if (!drag.current) return;
    if (["Ruler", "ROI"].includes(tool)) {
      if (first) drag.current.start = p;
      if (drag.current.start)
        setDraft({ kind: tool, axis, start: drag.current.start, end: p });
      return;
    }
    if (["Brush", "Erase", "Add lesion"].includes(tool)) draw?.(p, first, axis);
    else if (first && tool === "Locate" && locate?.(p)) drag.current = null;
    else setPos(p);
  }
  const ratio = (w * s[a]) / (h * s[b]);
  return (
    <div className="plane">
      <div className="row">
        <b>
          {name} {cine ? " / Cine" : ""}
        </b>{" "}
        {subject}
        <div className="spacer" />
        {pos[c] + 1}/{d[c]} / {s[c].toFixed(2)} {vol.physical ? "mm" : "units"}
      </div>
      <div className="viewport">
        <canvas
          tabIndex={0}
          aria-label={name + " CT"}
          ref={ref}
          width={w}
          height={h}
          style={{
            width: "min(100cqw," + ratio * 100 + "cqh)",
            aspectRatio: String(ratio),
            height: "min(100cqh," + 100 / ratio + "cqw)",
            transform:
              "translate(" +
              pan[0] +
              "px," +
              pan[1] +
              "px) scale(" +
              zoom +
              ")",
            cursor: tool === "Pan" ? "grab" : "crosshair",
          }}
          onPointerDown={(e) => pointer(e, true)}
          onPointerMove={(e) => pointer(e, false)}
          onPointerLeave={() => setHover(null)}
          onDoubleClick={() =>
            tool === "W/L"
              ? adjust?.({ width: 400, level: 40 })
              : expand?.(name)
          }
          onPointerUp={() => {
            if (draft) mark?.(draft);
            setDraft(null);
            drag.current = null;
          }}
          onLostPointerCapture={() => {
            drag.current = null;
            setDraft(null);
          }}

          onKeyDown={(e) => {
            if (e.code === "Space") {
              e.preventDefault();
              play((p) => !p);
              return;
            }

            if (
              ["ArrowLeft", "ArrowRight", "ArrowDown", "ArrowUp"].includes(
                e.key,
              )
            ) {
              e.preventDefault();
              slide(
                pos[c] +
                  (e.shiftKey ? 10 : 1) *
                    (["ArrowUp", "ArrowRight"].includes(e.key) ? 1 : -1),
              );
            }
          }}
        />
        <i>{left}</i>
        <i>{right}</i>
        <i>{top}</i>
        <i>{bottom}</i>
      </div>
      <div className="readout">
        <span>
          W {width} / L {level}
        </span>
        <span>
          {hover &&
            hover.join(",") +
              " / " +
              ct[hover.reduce((n, v, i) => n + v * stride[i], 0)] +
              " HU"}{" "}
          {zoom}x
        </span>
      </div>
      <div className="ticks">
        {findings.map((f) => (
          <em
            key={f.id}
            style={{ left: (100 * f.point[c]) / (d[c] - 1) + "%" }}
          />
        ))}
      </div>
      <input
        aria-label={name + " slice"}
        type="range"
        min={0}
        max={d[c] - 1}
        value={pos[c]}
        onChange={(e) => slide(+e.target.value)}
      />
    </div>
  );
}
