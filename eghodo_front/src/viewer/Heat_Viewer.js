/** Shows a site scan as coloured points. The further a point is from the drawing, the darker its wine. */

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

export const COLOURS = [
  [0, "#b8afa8"],
  [1, "#b8afa8"],
  [1.01, "#e3b7a8"],
  [2.5, "#b55a63"],
  [5, "#542933"],
];

/** `far` is how many times the tolerance a point is away. */
export function colourOf(far, into = new THREE.Color()) {
  for (let index = 1; index < COLOURS.length; index++) {
    const [low, from] = COLOURS[index - 1];
    const [high, to] = COLOURS[index];
    if (far <= high) return into.set(from).lerp(new THREE.Color(to), (far - low) / (high - low));
  }
  return into.set(COLOURS.at(-1)[1]);
}

export default class Heat_Viewer {
  constructor(box) {
    this.box = box;
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setClearColor("#f6f5f3");
    this.canvas = this.renderer.domElement;
    this.canvas.setAttribute("aria-label", "The site scan in 3D. Drag to turn it.");
    box.append(this.canvas);
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(42, 1, 0.1, 2000);
    this.orbit = new OrbitControls(this.camera, this.canvas);
    this.orbit.addEventListener("change", () => this.draw());
    this.sizes = new ResizeObserver(() => this.resize());
    this.sizes.observe(box);
    this.stopped = new AbortController();
  }

  async load(files, tolerance) {
    const { signal } = this.stopped;
    const [about, raw] = await Promise.all([
      fetch(files.about, { signal }).then((answer) => answer.json()),
      fetch(files.points, { signal }).then((answer) => answer.arrayBuffer()),
    ]);
    if (signal.aborted) return;
    const packed = new Int16Array(raw);
    const places = new Float32Array(about.count * 3);
    const colours = new Uint8Array(about.count * 3);
    const table = Array.from({ length: 256 }, (_, step) => colourOf(step / 50));
    for (let i = 0; i < about.count; i++) {
      const [x, y, z, far] = packed.subarray(i * 4, i * 4 + 4);
      places[i * 3] = x * about.scale + about.middle[0];
      places[i * 3 + 1] = z * about.scale + about.middle[2];
      places[i * 3 + 2] = -(y * about.scale + about.middle[1]);
      const colour = table[Math.min(255, Math.round((far / tolerance) * 50))];
      colours[i * 3] = colour.r * 255;
      colours[i * 3 + 1] = colour.g * 255;
      colours[i * 3 + 2] = colour.b * 255;
    }
    const shape = new THREE.BufferGeometry();
    shape.setAttribute("position", new THREE.BufferAttribute(places, 3));
    shape.setAttribute("color", new THREE.BufferAttribute(colours, 3, true));
    // Only one floor is shown at a time, cut off below its ceiling, so you can look inside.
    this.low = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    this.high = new THREE.Plane(new THREE.Vector3(0, -1, 0), 0);
    this.renderer.localClippingEnabled = true;
    const look = new THREE.PointsMaterial({
      size: 0.07, vertexColors: true, clippingPlanes: [this.low, this.high],
    });
    this.points = new THREE.Points(shape, look);
    this.scene.add(this.points);
    this.about = about;
    this.resize();
  }

  /** `storey` has its elevation and ceiling, and `outline` says where the house stands. */
  showStorey(storey) {
    if (!this.points) return;
    this.low.constant = -(storey.elevation - 0.12);
    this.high.constant = storey.elevation + storey.ceiling - 0.12;
    const points = storey.outline.flat(2);
    const xs = points.map(([x]) => x);
    const ys = points.map(([, y]) => y);
    const [x1, x2, y1, y2] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const middle = new THREE.Vector3((x1 + x2) / 2, storey.elevation + 1, -(y1 + y2) / 2);
    const far = Math.hypot(x2 - x1, y2 - y1) * 1.25;
    this.orbit.target.copy(middle);
    this.camera.position.set(middle.x - far * 0.4, middle.y + far * 0.95, middle.z + far * 0.65);
    this.orbit.update();
    this.draw();
  }

  /** Look at one snag from close by. */
  lookAt([x, y, z]) {
    const spot = new THREE.Vector3(x, z, -y);
    const way = this.camera.position.clone().sub(this.orbit.target).normalize();
    this.orbit.target.copy(spot);
    this.camera.position.copy(spot).addScaledVector(way, 6);
    if (this.mark) this.scene.remove(this.mark);
    const look = new THREE.MeshBasicMaterial({ color: "#542933", depthTest: false, transparent: true, opacity: 0.85 });
    this.mark = new THREE.Mesh(new THREE.TorusGeometry(0.3, 0.025, 8, 40), look);
    this.mark.position.copy(spot);
    this.scene.add(this.mark);
    this.orbit.update();
    this.draw();
  }

  draw() {
    this.mark?.quaternion.copy(this.camera.quaternion);
    this.renderer.render(this.scene, this.camera);
  }

  resize() {
    const { clientWidth, clientHeight } = this.box;
    if (!clientWidth || !clientHeight) return;
    this.renderer.setSize(clientWidth, clientHeight);
    this.camera.aspect = clientWidth / clientHeight;
    this.camera.updateProjectionMatrix();
    this.draw();
  }

  dispose() {
    this.stopped.abort();
    this.sizes.disconnect();
    this.orbit.dispose();
    this.points?.geometry.dispose();
    this.points?.material.dispose();
    this.renderer.dispose();
    this.canvas.remove();
  }
}
