import { useEffect, useRef, useState } from "react";
import { api } from "./api";

function buildSurfaces(THREE, group, data, spacing) {
  const words = new Uint32Array(data);
  let i = 0;
  while (i < words.length) {
    const id = words[i++],
      count = words[i++] * 3,
      indices = words[i++];
    if (!count || !indices || i + count + indices > words.length)
      throw Error("Incomplete surface data");
    const geometry = new THREE.BufferGeometry();
    const points = new Float32Array(data, i * 4, count);
    i += count;
    geometry.setAttribute("position", new THREE.BufferAttribute(points, 3));
    geometry.setIndex(
      new THREE.BufferAttribute(words.subarray(i, i + indices), 1),
    );
    i += indices;
    geometry.scale(...spacing);
    geometry.computeVertexNormals();
    const material = new THREE.MeshPhongMaterial({
      color: id ? 0xffaa19 : 0x328eff,
      transparent: !id,
      depthWrite: !!id,
      side: THREE.DoubleSide,
      shininess: 18,
    });
    const mesh = new THREE.Mesh(geometry, material);
    mesh.userData.region = id;
    group.add(mesh);
  }
}

export default function Volume({
  sample,
  active = true,
  sid,
  revision,
  spacing,
  liver,
  lesion,
  opacity,
  reset,
  back,
  selected,
  hidden,
  point,
  select,
}) {
  const host = useRef(null),
    sceneRef = useRef(null);
  const [status, setStatus] = useState("loading");
  const compass = useRef(null);
  const [planes, toggle] = useState(false),
    [hint, help] = useState(false);
  const [clip, setClip] = useState(100);
  const pick = useRef(select);
  pick.current = select;
  const [attempt, retry] = useState(0);

  useEffect(() => {
    const container = host.current;
    const controller = new AbortController();
    const { signal } = controller;
    let renderer, controls, observer, group;
    function release() {
      controller.abort();
      observer?.disconnect();
      controls?.dispose();
      group?.children.forEach((mesh) => {
        mesh.geometry.dispose();
        mesh.material.dispose();
      });
      renderer?.dispose();
      renderer?.domElement.remove();
      renderer = controls = group = sceneRef.current = null;
    }
    function fail() {
      if (signal.aborted) return;
      release();
      setStatus("error");
    }
    async function load() {
      setStatus("loading");

      const [THREE, { OrbitControls }, response] = await Promise.all([
        import("three"),
        import("three/addons/controls/OrbitControls.js"),
        sample
          ? sample(signal)
          : api(
              "/studies/" + sid + "/" + revision + "/surfaces",
              undefined,
              "GET",
              true,
              signal,
            ),
      ]);
      const data = await response.arrayBuffer();
      if (signal.aborted) return;
      if (!data.byteLength || data.byteLength > 32 * 1024 * 1024)
        throw Error("Surface size");
      renderer = new THREE.WebGLRenderer({ antialias: true });
      renderer.localClippingEnabled = true;
      const canvas = renderer.domElement;
      canvas.addEventListener("webglcontextlost", fail, { signal });
      container.appendChild(canvas);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
      renderer.setClearColor(0x0c161e);
      const scene = new THREE.Scene();
      group = new THREE.Group();
      buildSurfaces(THREE, group, data, spacing);
      const sphere = new THREE.Box3()
        .setFromObject(group)
        .getBoundingSphere(new THREE.Sphere());
      group.position.copy(sphere.center).negate();
      const radius = sphere.radius;
      for (const mesh of [...group.children]) {
        if (!mesh.userData.region) continue;
        mesh.geometry.computeBoundingSphere();
        const { center, radius: r } = mesh.geometry.boundingSphere;
        const outer = Math.max(6, r * 1.2);
        const ring = new THREE.Mesh(
          new THREE.RingGeometry(outer * 0.9, outer, 48),
          new THREE.MeshBasicMaterial({
            color: 0xffffff,
            side: THREE.DoubleSide,
            transparent: true,
            depthTest: false,
            depthWrite: false,
          }),
        );
        ring.position.copy(center);
        ring.userData = {
          region: mesh.userData.region,
          halo: true,
          small: r < 4,
        };
        ring.renderOrder = 5;
        group.add(ring);
      }
      for (let i = 0; i < 3; i++) {
        const panel = new THREE.Mesh(
          new THREE.PlaneGeometry(radius * 2, radius * 2),
          new THREE.MeshBasicMaterial({
            color: 0x73e8dc,
            transparent: true,
            opacity: 0.12,
            depthWrite: false,
            side: THREE.DoubleSide,
          }),
        );
        panel.userData.axis = i;
        panel.visible = false;
        panel.position.copy(sphere.center);
        if (i === 0) panel.rotation.y = Math.PI / 2;
        if (i === 1) panel.rotation.x = Math.PI / 2;
        group.add(panel);
      }
      const camera = new THREE.PerspectiveCamera(
        40,
        1,
        radius / 1000,
        radius * 100,
      );
      camera.up.set(0, 0, 1);
      const light = new THREE.DirectionalLight(0xffffff, 2);
      light.position.set(1, 2, 3);
      camera.add(light);
      scene.add(group, camera, new THREE.AmbientLight(0xffffff, 1.3));
      controls = new OrbitControls(camera, canvas);
      controls.minDistance = radius * 0.15;
      controls.maxDistance = radius * 30;
      function draw() {
        if (signal.aborted) return;
        for (const mesh of group.children)
          if (mesh.userData.halo) mesh.quaternion.copy(camera.quaternion);
        renderer.render(scene, camera);
        const ctx = compass.current?.getContext("2d");
        if (ctx) {
          ctx.clearRect(0, 0, 90, 90);
          ctx.font = "bold 11px sans-serif";
          ctx.textAlign = "center";
          const inv = camera.quaternion.clone().invert();
          ["R", "A", "S", "L", "P", "I"].forEach((name, i) => {
            const v = new THREE.Vector3()
              .setComponent(i % 3, i < 3 ? 1 : -1)
              .applyQuaternion(inv);
            if (v.z < -0.95) return;
            ctx.strokeStyle = "#5ca7a4";
            ctx.fillStyle = "#ffffff";
            ctx.beginPath();
            ctx.moveTo(45, 45);
            ctx.lineTo(45 + 25 * v.x, 45 - 25 * v.y);
            ctx.stroke();
            ctx.fillText(name, 45 + 34 * v.x, 49 - 34 * v.y);
          });
        }
      }
      const plane = new THREE.Plane(new THREE.Vector3(0, 0, -1), radius);
      function home(key = "Anterior") {
        const dir = {
          Anterior: [0, 1, 0],
          Posterior: [0, -1, 0],
          Left: [-1, 0, 0],
          Right: [1, 0, 0],
          Superior: [0, 0, 1],
        }[key];
        camera.up.set(
          0,
          key === "Superior" ? 1 : 0,
          key === "Superior" ? 0 : 1,
        );
        camera.position
          .set(...dir)
          .multiplyScalar((radius * 3.2) / Math.min(1, camera.aspect));
        controls.target.set(0, 0, 0);
        camera.lookAt(0, 0, 0);
        controls.update();
        draw();
      }
      function resize() {
        if (!container.clientWidth || !container.clientHeight) return;
        if (signal.aborted) return;
        const w = Math.max(1, container.clientWidth),
          h = Math.max(1, container.clientHeight);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h);
        draw();
      }
      resize();
      home();
      observer = new ResizeObserver(resize);
      observer.observe(container);
      controls.addEventListener("change", draw);
      const ray = new THREE.Raycaster();
      let start;
      canvas.addEventListener(
        "pointerdown",
        (e) => {
          help(false);
          start = [e.clientX, e.clientY];
        },
        { signal },
      );
      canvas.addEventListener(
        "pointerup",
        (e) => {
          if (
            !start ||
            e.button !== 0 ||
            Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 4
          )
            return;
          const rect = canvas.getBoundingClientRect();
          ray.setFromCamera(
            new THREE.Vector2(
              (2 * (e.clientX - rect.left)) / rect.width - 1,
              1 - (2 * (e.clientY - rect.top)) / rect.height,
            ),
            camera,
          );
          const hit = ray
            .intersectObjects(
              group.children.filter((m) => m.visible && m.userData.region),
              false,
            )
            .find((h) => plane.distanceToPoint(h.point) >= 0);
          pick.current(hit?.object.userData.region || 0);
        },
        { signal },
      );
      sceneRef.current = { group, draw, home, plane, radius };
      setStatus("ready");
    }
    load().catch(fail);
    return release;
  }, [sid, revision, spacing, attempt, sample]);

  useEffect(() => {
    const view = sceneRef.current;
    if (!view || !active) return;
    for (const mesh of view.group.children) {
      view.plane.constant = view.radius * (clip / 50 - 1);
      mesh.material.clippingPlanes = [view.plane];
      const id = mesh.userData.region;
      const axis = mesh.userData.axis;
      if (axis !== undefined) {
        mesh.visible = planes;
        mesh.position.setComponent(axis, point[axis] * spacing[axis]);
        continue;
      }
      mesh.visible = id ? lesion && !hidden.includes(id) : liver;
      if (mesh.userData.halo) {
        mesh.visible = mesh.visible && (mesh.userData.small || id === selected);
        mesh.material.color.set(id === selected ? 0xffffff : 0xffb125);
        continue;
      }
      if (!id) mesh.material.opacity = opacity;
    }
    view.draw();
  }, [
    status,
    liver,
    lesion,
    opacity,
    selected,
    clip,
    hidden,
    planes,
    point,
    active,
    spacing,
  ]);
  useEffect(() => {
    sceneRef.current?.home();
    setClip(100);
  }, [reset]);

  return (
    <div className="three">
      <div ref={host} />
      <canvas
        ref={compass}
        width={90}
        height={90}
        style={{
          position: "absolute",
          top: 0,
          right: 0,
          pointerEvents: "none",
        }}
      />
      <p role="status" className="surface-status">
        {status === "loading" ? (
          "Loading 3D…"
        ) : status === "error" ? (
          <>
            3D unavailable.{" "}
            <button onClick={() => retry(attempt + 1)}>Retry</button>{" "}
            <button onClick={back}>Return to slices</button>
          </>
        ) : (
          <>
            {" "}
            <button aria-label="3D help" onClick={() => help(!hint)}>
              ?
            </button>
            {hint && (
              <span>
                Drag to rotate, scroll to zoom, right-drag to pan. Click a
                candidate to select.
              </span>
            )}
            <button aria-pressed={planes} onClick={() => toggle(!planes)}>
              {planes ? "Hide planes" : "Show planes"}
            </button>
            {["Anterior", "Posterior", "Right", "Left", "Superior"].map((k) => (
              <button key={k} onClick={() => sceneRef.current?.home(k)}>
                {k}
              </button>
            ))}
            <button
              onClick={() => {
                sceneRef.current?.home();
                setClip(100);
                select(0);
              }}
            >
              Reset camera
            </button>
            <label>
              Axial clip{" "}
              <input
                aria-label="Axial clip"
                type="range"
                min={0}
                max={100}
                value={clip}
                onChange={(e) => setClip(+e.target.value)}
              />
            </label>
            {selected && lesion ? <strong>C{selected}</strong> : null}
            <span>Smoothed surface. Measurements use original masks.</span>
          </>
        )}
      </p>
    </div>
  );
}
