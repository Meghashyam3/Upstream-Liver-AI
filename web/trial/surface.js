import * as T from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { regions, liver, warp } from "./phantom.js";
export function surface(stage, select, fail) {
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
  renderer.localClippingEnabled = true;
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.6));
  const canvas = renderer.domElement;
  stage.append(canvas);
  const scene = new T.Scene(),
    camera = new T.PerspectiveCamera(40, 1, 1, 1600);
  const controls = new OrbitControls(camera, canvas);
  controls.minDistance = 100;
  controls.maxDistance = 800;
  const center = new T.Vector3(-118, -95, -76);
  const clip = new T.Plane(new T.Vector3(0, -1, 0), 0);
  const meshes = [liver, ...regions].map(([x, y, z, a, b, c], i) => {
    const geo = new T.SphereGeometry(1, 64, 40);
    geo.scale(a, b, c);
    geo.translate(-x, -y, -z);
    if (!i) {
      const pos = geo.attributes.position;
      for (let j = 0; j < pos.count; j++)
        pos.setY(j, -warp(-pos.getX(j), -pos.getY(j), -pos.getZ(j)));
      geo.computeVertexNormals();
    }
    const mat = new T.MeshPhongMaterial({
      color: i ? 0xffb242 : 0x28c9bb,
      transparent: !i,
      depthWrite: !!i,
      side: T.DoubleSide,
      clippingPlanes: i ? [] : [clip],
    });
    const mesh = new T.Mesh(geo, mat);
    scene.add(mesh);
    return mesh;
  });
  scene.add(new T.HemisphereLight(0xffffff, 0xbbccdd, 1.6));
  const light = new T.DirectionalLight(0xffffff, 2);
  light.position.set(-2, 3, 5);
  scene.add(light);
  const draw = () => {
    if (!stage.clientWidth) return;
    const d = camera.position.clone().sub(controls.target);
    const axis = [Math.abs(d.x), Math.abs(d.y), Math.abs(d.z)];
    document.querySelector("#pose").textContent = [
      d.x > 0 ? "Right" : "Left",
      d.y > 0 ? "Front" : "Back",
      d.z > 0 ? "Top" : "Bottom",
    ][axis.indexOf(Math.max(...axis))];
    renderer.render(scene, camera);
  };
  controls.addEventListener("change", draw);
  const resize = () => {
    if (!stage.clientWidth) return;
    renderer.setSize(stage.clientWidth, stage.clientHeight);
    camera.aspect = stage.clientWidth / stage.clientHeight;
    camera.updateProjectionMatrix();
    draw();
  };
  const observer = new ResizeObserver(resize);
  observer.observe(stage);
  canvas.addEventListener(
    "webglcontextlost",
    () => {
      observer.disconnect();
      controls.dispose();
      meshes.forEach((m) => {
        m.geometry.dispose();
        m.material.dispose();
      });
      renderer.dispose();
      canvas.remove();
      fail();
    },
    { once: true },
  );
  function pose(view) {
    controls.target.copy(center);
    camera.up.set(0, 0, 1);
    const direction = {
      front: [0, 1, 0],
      side: [1, 0, 0],
      top: [0, 0.0001, 1],
      resetCam: [-0.32, 1, 0.48],
    }[view];
    camera.position
      .copy(center)
      .addScaledVector(
        new T.Vector3(...direction).normalize(),
        290 / Math.min(1, camera.aspect),
      );
    controls.update();
    draw();
  }
  let start;
  canvas.addEventListener(
    "pointerdown",
    (e) => (start = [e.clientX, e.clientY]),
  );
  canvas.addEventListener("pointerup", (e) => {
    if (
      !start ||
      e.button ||
      Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 5
    )
      return;
    const r = canvas.getBoundingClientRect(),
      ray = new T.Raycaster();
    ray.setFromCamera(
      {
        x: (2 * (e.clientX - r.left)) / r.width - 1,
        y: 1 - (2 * (e.clientY - r.top)) / r.height,
      },
      camera,
    );
    const hit = ray.intersectObjects(
      meshes.slice(1).filter((m) => m.visible),
    )[0];
    if (hit) select(meshes.indexOf(hit.object) - 1);
  });
  resize();
  pose("resetCam");
  return {
    pose,
    update(id, show, marks, alpha, cut) {
      meshes[0].visible = show;
      meshes[0].material.opacity = alpha / 100;
      clip.constant = -(30 + (130 * cut) / 100);
      meshes.slice(1).forEach((m, i) => {
        m.visible = marks;
        m.material.color.setHex(i === id ? 0xffdb75 : 0xff941c);
        m.material.emissive.setHex(i === id ? 0x995000 : 0);
      });
      draw();
    },
  };
}
