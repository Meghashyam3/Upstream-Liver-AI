import { regions, regionAt, sample, volume } from "./phantom.js";
import { surface } from "./surface.js";
const $ = (id) => document.getElementById(id);
if (location.protocol === "file:") {
  document.querySelector(".logo").removeAttribute("href");
  document.querySelector("footer a").hidden = true;
}
const offline = "<!doctype html>" + document.documentElement.outerHTML;
$("download").onclick = () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([offline], { type: "text/html" }));
  a.download = "Upstream-demo.html";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
};
let point,
  selected,
  model,
  advanced = false,
  measuring = false,
  marks = [],
  step = 0;
const planes = { ct: [0, 1, 2], cor: [0, 2, 1], sag: [1, 2, 0] };
const value = (id) => Number($(id).value);
const pressed = (id, on) => $(id).setAttribute("aria-pressed", String(on));
function paint(id) {
  const canvas = $(id),
    { width: w, height: h } = canvas,
    ctx = canvas.getContext("2d");
  const [a, b, c] = planes[id],
    p = point.slice(),
    img = ctx.createImageData(w, h);
  const split = id === "ct" ? value("split") * 0.01 * w : w;
  const width = value("width"),
    level = value("level"),
    liver = $("liver").checked,
    lesions = $("lesions").checked;
  for (let y = 0, t = 0; y < h; y++) {
    p[b] = y;
    for (let x = 0; x < w; x++) {
      p[a] = x;
      const [hu, label] = sample(...p);
      const g = Math.max(0, Math.min(255, 128 + (255 * (hu - level)) / width));
      const color =
        x >= split
          ? null
          : label > 1 && lesions
            ? [255, 169, 35]
            : label && liver
              ? [28, 212, 183]
              : null;
      const k = color ? (label > 1 && lesions ? 0.8 : 0.38) : 0;
      for (let j = 0; j < 3; j++)
        img.data[t++] = color ? g * (1 - k) + k * color[j] : g;
      img.data[t++] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  ctx.lineWidth = 1;
  if (advanced) {
    ctx.strokeStyle = "#ffffff80";
    ctx.beginPath();
    ctx.moveTo(point[a], 0);
    ctx.lineTo(point[a], h);
    ctx.moveTo(0, point[b]);
    ctx.lineTo(w, point[b]);
    ctx.stroke();
  }
  if (selected >= 0 && lesions) {
    const r = regions[selected],
      f = 1 - ((point[c] - r[c]) / r[c + 3]) ** 2;
    if (f >= 0 && r[a] < split) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, split, h);
      ctx.clip();
      ctx.strokeStyle = "white";
      ctx.beginPath();
      ctx.ellipse(
        r[a],
        r[b],
        r[a + 3] * Math.sqrt(f) + 2,
        r[b + 3] * Math.sqrt(f) + 2,
        0,
        0,
        Math.PI * 2,
      );
      ctx.stroke();
      ctx.fillStyle = "white";
      ctx.fillText(String(selected + 1), r[a] + r[a + 3] + 4, r[b]);
      ctx.restore();
    }
  }
  ctx.fillStyle = "white";
  ctx.font = "bold 10px system-ui";
  ctx.fillText(id === "sag" ? "A" : "R", 6, h / 2);
  ctx.fillText(id === "sag" ? "P" : "L", w - 12, h / 2);
  ctx.fillText(id === "ct" ? "A" : "S", w / 2, 13);
  ctx.fillText(id === "ct" ? "P" : "I", w / 2, h - 6);
  if (id === "ct" && marks.length) {
    ctx.strokeStyle = "#fff";
    ctx.beginPath();
    marks.forEach(([x, y]) => {
      ctx.lineTo(x, y);
      ctx.fillRect(x - 1, y - 1, 3, 3);
    });
    ctx.stroke();
  }
}
function draw() {
  const [x, y, z] = point;
  $("slice").value = z + 1;
  $("x").value = x;
  $("y").value = y;
  $("number").textContent = "Slice " + (z + 1) + " / 160";
  $("divider").style.left = value("split") + "%";
  $("w").textContent = value("width");
  $("l").textContent = value("level");
  paint("ct");
  if (advanced) {
    paint("cor");
    paint("sag");
  }
  if (!$("surface").hidden)
    model?.update(
      selected,
      $("liver").checked,
      $("lesions").checked,
      value("opacity"),
      value("clip"),
    );
  regions.forEach((r, i) => {
    $("card" + i).classList.toggle("active", selected === i);
    pressed("pick" + i, selected === i);
  });
}
function move(coords, id = -1) {
  point = coords;
  selected = id;
  marks = [];
  $("distance").textContent = "";
  draw();
}
function select(id) {
  $("lesions").checked = true;
  if (value("split") < 50) $("split").value = 80;
  move(regions[id].slice(0, 3), id);
}
function count() {
  $("count").textContent =
    Array.from(document.querySelectorAll("select")).filter(
      (s) => s.value !== "Pending",
    ).length + " of 2 reviewed";
}
regions.forEach((r, i) => {
  const el = document.createElement("article");
  el.id = "card" + i;
  el.innerHTML =
    '<button id="pick' +
    i +
    '">Candidate ' +
    (i + 1) +
    " · slice " +
    (r[2] + 1) +
    "</button><p>" +
    volume(r) +
    " mL · " +
    2 * r[3] +
    ' mm across</p><select aria-label="Decision for candidate ' +
    (i + 1) +
    '"><option>Pending</option><option>Accepted</option><option>Rejected</option><option>Unsure</option></select>';
  $("list").append(el);
  $("pick" + i).onclick = () => {
    select(i);
    if (innerWidth <= 1100) $("axial").scrollIntoView({ block: "start" });
  };
  el.querySelector("select").onchange = count;
});
$("reset").onclick = () => {
  document.querySelectorAll("select").forEach((s) => (s.selectedIndex = 0));
  count();
  select(0);
};
for (const [id, [a, b]] of Object.entries(planes)) {
  $(id).onclick = (e) => {
    const el = $(id),
      r = el.getBoundingClientRect(),
      p = point.slice();
    p[a] = Math.floor(((e.clientX - r.left) * el.width) / r.width);
    p[b] = Math.floor(((e.clientY - r.top) * el.height) / r.height);
    if (measuring && id === "ct") {
      if (marks.length === 2) marks = [];
      marks.push(p);
      $("distance").textContent =
        marks.length === 2
          ? Math.hypot(p[0] - marks[0][0], p[1] - marks[0][1]).toFixed(1) +
            " mm"
          : "Choose endpoint";
      paint("ct");
      return;
    }
    const hit = regionAt(...p);
    if (hit >= 0) select(hit);
    else move(p);
  };
}
$("measure").onclick = () => {
  measuring = !measuring;
  pressed("measure", measuring);
  marks = [];
  $("distance").textContent = measuring ? "Choose two points" : "";
  paint("ct");
};
$("advanced").onclick = () => {
  advanced = !advanced;
  $("extra").hidden = !advanced;
  pressed("advanced", advanced);
  if (!advanced && measuring) $("measure").click();
  draw();
};
for (const id of ["opacity", "clip", "width", "level", "liver", "lesions"])
  $(id).oninput = draw;
for (const [axis, id] of ["x", "y", "slice"].entries())
  $(id).oninput = () => {
    const p = point.slice();
    p[axis] = value(id) - (axis === 2 ? 1 : 0);
    move(p, regionAt(...p));
  };
$("ct").onwheel = (e) => {
  if (e.ctrlKey || !e.deltaY) return;
  e.preventDefault();
  $("slice").value = value("slice") + Math.sign(e.deltaY);
  $("slice").oninput();
};
$("split").oninput = () => {
  $("divider").style.left = value("split") + "%";
  paint("ct");
};
$("divider").onpointerdown = (e) => $("divider").setPointerCapture(e.pointerId);
$("divider").onpointermove = (e) => {
  if (!$("divider").hasPointerCapture(e.pointerId)) return;
  const rect = $("ct").getBoundingClientRect();
  $("split").value = ((e.clientX - rect.left) * 100) / rect.width;
  $("split").oninput();
};
function visible(show) {
  $("surface").hidden = !show;
  $("three").textContent = show ? "Hide 3D" : "Show 3D";
  pressed("three", show);
  $("panes").classList.toggle("dual", show);
}
function fallback() {
  visible(false);
  $("fallback").hidden = false;
  $("three").disabled = true;
}
$("three").onclick = () => {
  const show = $("surface").hidden;
  visible(show);
  if (show) {
    try {
      model ??= surface($("stage"), select, fallback);
      draw();
      if (innerWidth < 761) $("surface").scrollIntoView({ block: "nearest" });
    } catch {
      fallback();
    }
  }
};
for (const id of ["front", "side", "top", "resetCam"])
  $(id).onclick = () => model.pose(id);
const steps = [
  "A CT scan is a stack of thin images called slices. Scroll over the image or use the Slice slider to move through the stack.",
  "The liver is an organ in the upper abdomen. Drag Compare to reveal the teal overlay or the original image.",
  "The amber candidate is an area for review. Choose Candidate 2 to see a smaller example. Volume tells you how much space it occupies.",
  "Select Show 3D to explore the liver from different angles. Click an amber region to jump to its slice. You can also stay in 2D.",
  "Practice accepting or rejecting a suggestion. Reset practice clears both decisions. Nothing is submitted.",
];
function guide(n) {
  step = n;
  $("guide").hidden = n < 0 || n >= steps.length;
  if ($("guide").hidden) {
    $("tour").focus();
    return;
  }
  if (n === 0 || n === 2) select(n === 0 ? 0 : 1);
  $("step").textContent = n + 1 + " / " + steps.length + " · " + steps[n];
  $("back").disabled = n === 0;
  $("next").textContent = n === steps.length - 1 ? "Finish" : "Next";
  $("next").focus();
}
$("tour").onclick = $("restart").onclick = () => guide(0);
$("back").onclick = () => guide(step - 1);
$("next").onclick = () => guide(step + 1);
$("skip").onclick = () => guide(-1);
count();
select(0);
