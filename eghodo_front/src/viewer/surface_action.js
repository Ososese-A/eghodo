/** Draws the surface patterns here in the browser, so there are no pictures to download. */

import * as THREE from "three";

function random(seed) {
  let value = seed;
  return () => {
    value = (value * 16807) % 2147483647;
    return value / 2147483647;
  };
}

function draw(size, metres, paint) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  paint(canvas.getContext("2d"), size, random(7));
  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.colorSpace = THREE.SRGBColorSpace;
  // The model gives its sizes in metres, so the pattern says how many metres it covers.
  texture.repeat.set(1 / metres, 1 / metres);
  texture.anisotropy = 4;
  return texture;
}

function speckle(pen, size, next, count, strength) {
  for (let i = 0; i < count; i++) {
    const dark = next() > 0.5;
    pen.fillStyle = dark ? `rgba(0,0,0,${strength * next()})` : `rgba(255,255,255,${strength})`;
    pen.fillRect(next() * size, next() * size, 1 + next() * 2, 1 + next() * 2);
  }
}

function planks(pen, size, next) {
  const rows = 8;
  const height = size / rows;
  for (let row = 0; row < rows; row++) {
    const shift = next() * size;
    for (let part = 0; part < 2; part++) {
      const light = 82 + next() * 14;
      const left = (shift + (part * size) / 2) % size;
      for (const x of [left, left - size]) {
        pen.fillStyle = `hsl(33 32% ${light}%)`;
        pen.fillRect(x, row * height, size / 2, height);
        pen.fillStyle = "rgba(60,30,10,0.45)";
        pen.fillRect(x, row * height, 1.5, height);
      }
    }
    for (let line = 0; line < 14; line++) {
      pen.fillStyle = `rgba(90,55,25,${0.03 + next() * 0.09})`;
      pen.fillRect(0, row * height + next() * height, size, 0.6 + next() * 1.2);
    }
    pen.fillStyle = "rgba(60,30,10,0.45)";
    pen.fillRect(0, row * height, size, 1.5);
  }
}

function tiles(pen, size, next) {
  const rows = 8;
  const height = size / rows;
  for (let row = 0; row < rows; row++) {
    pen.fillStyle = `hsl(350 8% ${84 + next() * 10}%)`;
    pen.fillRect(0, row * height, size, height);
    pen.fillStyle = "rgba(0,0,0,0.35)";
    pen.fillRect(0, row * height, size, 3);
    for (let part = 0; part < 6; part++) {
      pen.fillRect(((part + (row % 2) / 2) * size) / 6, row * height, 2, height);
    }
  }
}

const plain = (colour, count, strength) => (pen, size, next) => {
  pen.fillStyle = colour;
  pen.fillRect(0, 0, size, size);
  speckle(pen, size, next, count, strength);
};

export function makeSurfaces() {
  return {
    floor: draw(1024, 1.8, planks),
    wall: draw(256, 1.2, plain("#fbfbfa", 900, 0.035)),
    outside: draw(256, 0.9, plain("#f6f5f3", 2600, 0.09)),
    ground: draw(512, 3, plain("#e6ead9", 16000, 0.17)),
    roof: draw(512, 2.4, tiles),
    stair: draw(1024, 1.8, planks),
  };
}

/** A soft sky all around: pale at the horizon and deeper above. */
export function makeSky() {
  const canvas = document.createElement("canvas");
  canvas.width = 4;
  canvas.height = 256;
  const pen = canvas.getContext("2d");
  const shade = pen.createLinearGradient(0, 0, 0, 256);
  shade.addColorStop(0, "#7ea6cf");
  shade.addColorStop(0.35, "#b5cde2");
  shade.addColorStop(0.5, "#f1ece4");
  shade.addColorStop(0.52, "#aeb59b");
  shade.addColorStop(1, "#8d9679");
  pen.fillStyle = shade;
  pen.fillRect(0, 0, 4, 256);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  const look = new THREE.MeshBasicMaterial({
    map: texture,
    side: THREE.BackSide,
    toneMapped: false,
    depthWrite: false,
  });
  const sky = new THREE.Mesh(new THREE.SphereGeometry(120, 24, 24), look);
  sky.renderOrder = -1;
  return sky;
}
