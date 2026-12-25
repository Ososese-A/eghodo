/**
 * Shows one house in 3D. It knows nothing about React: a component gives it an empty box on the
 * page, and it says through `onChange` which floor and room the visitor is in.
 */

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

import { contains, findPath, makeGrid, roomAt, step } from "./plan_action";
import { makeSky, makeSurfaces } from "./surface_action";

const WALK_SPEED = 1.9;
const FAST_SPEED = 3.6;
const KEYS = {
  ArrowUp: "ahead", KeyW: "ahead", ArrowDown: "back", KeyS: "back",
  ArrowLeft: "turnLeft", ArrowRight: "turnRight", KeyA: "left", KeyD: "right",
};
const INSIDE_LIGHT = 1.35;
const OUTSIDE_LIGHT = 0.62;

/** The plan has z up, and the picture has y up. */
const toScene = ([x, y], height) => new THREE.Vector3(x, height, -y);

export default class House_Viewer {
  constructor(box, onChange = () => {}) {
    this.box = box;
    this.onChange = onChange;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    this.canvas = this.renderer.domElement;
    this.canvas.tabIndex = 0;
    this.canvas.setAttribute("aria-label", "3D view of the house. Use the arrow keys to walk.");
    box.append(this.canvas);

    this.scene = new THREE.Scene();
    this.scene.add(makeSky());
    this.camera = new THREE.PerspectiveCamera(68, 1, 0.04, 260);
    this.camera.rotation.order = "YXZ";
    this.orbit = new OrbitControls(this.camera, this.canvas);
    this.orbit.enabled = false;
    this.orbit.maxPolarAngle = 1.45;

    this.mode = "walk";
    this.storey = 0;
    this.spot = [0, 0];
    this.turn = 0;
    this.tilt = 0;
    this.path = [];
    this.keys = new Set();
    this.grids = [];
    this.meshes = [];
    this.clock = 0;
    this.stopped = new AbortController();
    this.listen();
    this.sizes = new ResizeObserver(() => this.resize());
    this.sizes.observe(box);
  }

  /** `files` holds the three addresses: scene, model and light. */
  async load(files, onProgress = () => {}) {
    const loader = new GLTFLoader();
    const [about, model, light] = await Promise.all([
      fetch(files.scene, { signal: this.stopped.signal }).then((answer) => {
        if (!answer.ok) throw new Error("The house could not be loaded.");
        return answer.json();
      }),
      loader.loadAsync(files.model, ({ loaded, total }) => total && onProgress(loaded / total)),
      new THREE.TextureLoader().loadAsync(files.light),
    ]);
    // The page may have been closed while the files were on their way.
    if (this.stopped.signal.aborted) return;
    this.about = about;
    light.flipY = false;
    light.channel = 1;
    light.colorSpace = THREE.SRGBColorSpace;
    this.dress(model.scene, light);
    this.grids = about.storeys.map((storey) => storey.walk.length && makeGrid(storey.walk));
    const first = about.views[0];
    if (first) this.goTo(first);
    else this.setMode("dollhouse");
    this.resize();
    this.renderer.setAnimationLoop((time) => this.frame(time));
  }

  dress(house, light) {
    const surfaces = makeSurfaces();
    house.traverse((mesh) => {
      if (!mesh.isMesh) return;
      const [storey, kind, material] = mesh.name.split("|");
      Object.assign(mesh.userData, { storey: Number(storey), kind });
      const shade = mesh.material.color.clone();
      mesh.material.dispose();
      if (kind === "glass") {
        mesh.material = new THREE.MeshBasicMaterial({
          color: 0xdcebf5, transparent: true, opacity: 0.16, side: THREE.DoubleSide, depthWrite: false,
        });
      } else {
        // The light is already in the picture, so the cheapest kind of surface is enough.
        mesh.material = new THREE.MeshBasicMaterial({
          color: shade, map: surfaces[material] || null, vertexColors: material === "furniture",
          lightMap: light, lightMapIntensity: this.about.white * Math.PI,
        });
      }
      this.meshes.push(mesh);
    });
    this.scene.add(house);
  }

  // Moving around

  goTo(view) {
    this.setMode("walk");
    this.path = [];
    this.storey = view.storey;
    this.spot = [...view.from];
    this.lookAt(view.to);
    this.tilt = -0.05;
    this.tell();
  }

  goToRoom(id) {
    const view = this.about.views.find((option) => option.room === id);
    if (view) this.goTo(view);
  }

  goToStorey(number) {
    if (this.mode === "dollhouse") {
      this.storey = number;
      this.showStoreys();
      this.tell();
      return;
    }
    const view = this.about.views.find((option) => option.storey === number);
    if (view) this.goTo(view);
  }

  walkInside() {
    this.setMode("walk");
    this.goToStorey(this.storey);
  }

  walkTo(spot) {
    const grid = this.grids[this.storey];
    this.path = (grid && findPath(grid, this.spot, spot)) || [];
  }

  lookAt([x, y]) {
    this.turn = Math.atan2(-(x - this.spot[0]), y - this.spot[1]);
  }

  setMode(mode) {
    if (mode === this.mode) return;
    this.mode = mode;
    this.orbit.enabled = mode === "dollhouse";
    this.camera.fov = mode === "dollhouse" ? 40 : 68;
    this.resize();
    if (mode === "dollhouse") {
      const { target, position } = this.dollhouseView(-0.65, 0.85);
      this.camera.position.copy(position);
      this.orbit.target.copy(target);
      this.orbit.update();
    }
    this.showStoreys();
    this.tell();
  }

  /** From above, at an angle. Far enough away that the whole house fits. */
  dollhouseView(around, up, closer = 1) {
    const [x1, y1, x2, y2] = this.about.bounds;
    const height = this.about.storeys[this.storey].elevation + 1.2;
    const target = toScene([(x1 + x2) / 2, (y1 + y2) / 2], height);
    const size = Math.hypot(x2 - x1, y2 - y1);
    const wide = Math.min(1, this.camera.aspect);
    const far = ((size * 0.78) / Math.tan(THREE.MathUtils.degToRad(20)) / wide / 1.25) * closer;
    const position = new THREE.Vector3(
      target.x + far * Math.cos(up) * Math.sin(around),
      target.y + far * Math.sin(up),
      target.z + far * Math.cos(up) * Math.cos(around),
    );
    return { target, position };
  }

  /** The dollhouse has no roof, no ceilings and nothing above the chosen floor. */
  showStoreys() {
    const open = this.mode === "dollhouse";
    for (const mesh of this.meshes) {
      const { storey, kind } = mesh.userData;
      mesh.visible = !open || (storey <= this.storey && kind !== "roof" && kind !== "ceiling");
    }
  }

  tell() {
    if (!this.about) return;
    const room = roomAt(this.about.storeys[this.storey], this.spot);
    const state = { mode: this.mode, storey: this.storey, room: room?.id || null };
    const key = JSON.stringify(state);
    if (key === this.told) return;
    this.told = key;
    this.room = room;
    this.onChange(state);
  }

  // The mouse, fingers and keys

  listen() {
    const { signal } = this.stopped;
    let hold = null;
    this.canvas.addEventListener("pointerdown", (event) => {
      this.canvas.focus({ preventScroll: true });
      if (this.mode !== "walk" || hold) return;
      hold = { id: event.pointerId, x: event.clientX, y: event.clientY, moved: 0 };
      this.canvas.setPointerCapture(event.pointerId);
    }, { signal });
    this.canvas.addEventListener("pointermove", (event) => {
      if (!hold || hold.id !== event.pointerId) return;
      const dx = event.clientX - hold.x;
      const dy = event.clientY - hold.y;
      hold = { ...hold, x: event.clientX, y: event.clientY, moved: hold.moved + Math.abs(dx) + Math.abs(dy) };
      const speed = 3.2 / Math.min(this.canvas.clientWidth, 900);
      this.turn += dx * speed;
      this.tilt = THREE.MathUtils.clamp(this.tilt + dy * speed, -1.2, 1.2);
    }, { signal });
    const release = (event) => {
      if (!hold || hold.id !== event.pointerId) return;
      if (event.type === "pointerup" && hold.moved < 8) this.tap(event);
      hold = null;
    };
    this.canvas.addEventListener("pointerup", release, { signal });
    this.canvas.addEventListener("pointercancel", release, { signal });
    this.canvas.addEventListener("keydown", (event) => {
      if (!KEYS[event.code] || this.mode !== "walk") return;
      event.preventDefault();
      this.path = [];
      this.keys.add(KEYS[event.code]);
      this.fast = event.shiftKey;
    }, { signal });
    this.canvas.addEventListener("keyup", (event) => this.keys.delete(KEYS[event.code]), { signal });
    this.canvas.addEventListener("blur", () => this.keys.clear(), { signal });
  }

  /** A tap on the floor walks there. A tap on a wall walks towards it. */
  tap(event) {
    const box = this.canvas.getBoundingClientRect();
    const pointer = new THREE.Vector2(
      ((event.clientX - box.left) / box.width) * 2 - 1,
      1 - ((event.clientY - box.top) / box.height) * 2,
    );
    const ray = new THREE.Raycaster();
    ray.setFromCamera(pointer, this.camera);
    const hit = ray.intersectObjects(this.meshes.filter((mesh) => mesh.userData.kind !== "glass"))[0];
    if (hit) this.walkTo([hit.point.x, -hit.point.z]);
  }

  // Drawing

  frame(time) {
    const passed = Math.min((time - this.clock) / 1000, 0.1);
    this.clock = time;
    if (this.mode === "walk") {
      this.move(passed);
      this.placeCamera();
    } else {
      this.orbit.update();
    }
    this.adjustLight(passed);
    this.renderer.render(this.scene, this.camera);
  }

  move(seconds) {
    const storey = this.about.storeys[this.storey];
    if (this.keys.has("turnLeft")) this.turn += 1.7 * seconds;
    if (this.keys.has("turnRight")) this.turn -= 1.7 * seconds;
    const ahead = this.keys.has("ahead") - this.keys.has("back");
    const side = this.keys.has("right") - this.keys.has("left");
    if (ahead || side) {
      const far = ((this.fast ? FAST_SPEED : WALK_SPEED) * seconds) / Math.hypot(ahead, side);
      const [sin, cos] = [Math.sin(this.turn), Math.cos(this.turn)];
      const way = [(-sin * ahead + cos * side) * far, (cos * ahead + sin * side) * far];
      this.spot = step(storey.walk, this.spot, way);
      this.tell();
    } else if (this.path.length) {
      this.followPath(seconds);
      this.tell();
    }
  }

  followPath(seconds) {
    const [x, y] = this.path[0];
    const way = [x - this.spot[0], y - this.spot[1]];
    const left = Math.hypot(...way);
    const far = FAST_SPEED * 0.75 * seconds;
    if (left <= far) {
      this.spot = this.path.shift();
      return;
    }
    this.spot = [this.spot[0] + (way[0] / left) * far, this.spot[1] + (way[1] / left) * far];
    if (left > 0.5) {
      const wanted = Math.atan2(-way[0], way[1]);
      const change = Math.atan2(Math.sin(wanted - this.turn), Math.cos(wanted - this.turn));
      this.turn += change * Math.min(1, 3 * seconds);
      this.tilt *= 1 - Math.min(1, 2 * seconds);
    }
  }

  placeCamera() {
    const height = this.about.storeys[this.storey].elevation + this.about.eye;
    this.camera.position.copy(toScene(this.spot, height));
    this.camera.rotation.set(this.tilt, this.turn, 0);
  }

  /** Eyes get used to the light: brighter indoors, darker in the sun. */
  adjustLight(seconds) {
    const wanted = this.mode === "walk" ? INSIDE_LIGHT : OUTSIDE_LIGHT;
    const part = seconds === undefined ? 1 : Math.min(1, seconds * 4);
    this.renderer.toneMappingExposure += (wanted - this.renderer.toneMappingExposure) * part;
  }

  resize() {
    const { clientWidth, clientHeight } = this.box;
    if (!clientWidth || !clientHeight || this.filming) return;
    this.renderer.setSize(clientWidth, clientHeight);
    this.camera.aspect = clientWidth / clientHeight;
    // A tall phone screen would otherwise show only a narrow strip of the room.
    const wide = this.mode === "walk" && this.camera.aspect < 1;
    this.camera.fov = this.mode === "dollhouse" ? 40 : wide ? 82 : 68;
    this.camera.updateProjectionMatrix();
  }

  /** Stop the live picture, so that a film can be drawn frame by frame. */
  startFilm(width, height) {
    this.renderer.setAnimationLoop(null);
    this.filming = { ratio: this.renderer.getPixelRatio(), mode: this.mode, spot: this.spot, storey: this.storey };
    this.renderer.setPixelRatio(1);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.fov = 62;
    this.camera.updateProjectionMatrix();
  }

  endFilm() {
    const { ratio, storey, spot } = this.filming;
    this.filming = null;
    this.renderer.setPixelRatio(ratio);
    Object.assign(this, { storey, spot });
    this.showStoreys();
    this.resize();
    this.renderer.setAnimationLoop((time) => this.frame(time));
  }

  /** One frame inside a room. `part` goes from 0 to 1 while the camera glides forward and turns a little. */
  drawRoom(view, part) {
    const way = [view.to[0] - view.from[0], view.to[1] - view.from[1]];
    const far = Math.hypot(...way) || 1;
    const storey = this.about.storeys[view.storey];
    let glide = Math.min(1.3, far * 0.45) * part;
    const at = (metres) => [view.from[0] + (way[0] / far) * metres, view.from[1] + (way[1] / far) * metres];
    while (glide > 0 && !contains(storey.walk, at(glide))) glide -= 0.05;
    this.camera.position.copy(toScene(at(Math.max(glide, 0)), storey.elevation + this.about.eye));
    this.camera.rotation.set(-0.06, Math.atan2(-way[0], way[1]) + (part - 0.5) * 0.35, 0);
    this.drawFilmFrame(INSIDE_LIGHT);
  }

  /** One frame of the whole house from outside, while the camera goes part of the way around it. */
  drawOutside(part) {
    const [x1, y1, x2, y2, top] = this.about.bounds;
    const size = Math.max(Math.hypot(x2 - x1, y2 - y1), top * 2);
    const around = -0.75 + part * 0.7;
    const middle = toScene([(x1 + x2) / 2, (y1 + y2) / 2], top * 0.42);
    this.camera.position.set(
      middle.x + Math.sin(around) * size * 1.25, top * 0.75, middle.z + Math.cos(around) * size * 1.25,
    );
    this.camera.lookAt(middle);
    this.drawFilmFrame(OUTSIDE_LIGHT);
  }

  drawFilmFrame(light) {
    this.renderer.toneMappingExposure = light;
    for (const mesh of this.meshes) mesh.visible = true;
    this.renderer.render(this.scene, this.camera);
  }

  /** A still jpg of what is on the screen now. */
  picture() {
    this.renderer.render(this.scene, this.camera);
    return new Promise((resolve) => this.canvas.toBlob(resolve, "image/jpeg", 0.92));
  }

  dispose() {
    this.stopped.abort();
    this.sizes.disconnect();
    this.renderer.setAnimationLoop(null);
    this.orbit.dispose();
    this.scene.traverse((mesh) => {
      mesh.geometry?.dispose();
      for (const texture of [mesh.material?.map, mesh.material?.lightMap]) texture?.dispose();
      mesh.material?.dispose();
    });
    this.renderer.dispose();
    this.canvas.remove();
  }
}
