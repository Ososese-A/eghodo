/** Small questions about the flat plan: is this spot free, which room is it in, how do I get there. */

const CELL = 0.12;

/** `shape` is a list of polygons, each with its outer ring first and its holes after that. */
export function contains(shape, [x, y]) {
  let inside = false;
  for (const polygon of shape) {
    for (const ring of polygon) {
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const [xi, yi] = ring[i];
        const [xj, yj] = ring[j];
        if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
      }
    }
  }
  return inside;
}

export function roomAt(storey, spot) {
  return storey.rooms.find((room) => contains(room.polygon, spot)) || null;
}

/** Move as far as the walls allow, and slide along them instead of stopping dead. */
export function step(walk, [x, y], [dx, dy]) {
  for (const next of [
    [x + dx, y + dy],
    [x + dx, y],
    [x, y + dy],
  ]) {
    if (contains(walk, next)) return next;
  }
  return [x, y];
}

export function seesClearly(walk, from, to) {
  const length = Math.hypot(to[0] - from[0], to[1] - from[1]);
  const parts = Math.ceil(length / 0.06);
  for (let i = 1; i <= parts; i++) {
    const part = i / parts;
    const spot = [from[0] + (to[0] - from[0]) * part, from[1] + (to[1] - from[1]) * part];
    if (!contains(walk, spot)) return false;
  }
  return true;
}

/** The free squares of one floor. Made once, because every path on that floor uses it. */
export function makeGrid(walk) {
  const points = walk.flat(2);
  const left = Math.min(...points.map(([x]) => x));
  const bottom = Math.min(...points.map(([, y]) => y));
  const width = Math.ceil((Math.max(...points.map(([x]) => x)) - left) / CELL) + 1;
  const height = Math.ceil((Math.max(...points.map(([, y]) => y)) - bottom) / CELL) + 1;
  const free = new Uint8Array(width * height);
  for (let j = 0; j < height; j++) {
    for (let i = 0; i < width; i++) {
      free[j * width + i] = contains(walk, [left + i * CELL, bottom + j * CELL]) ? 1 : 0;
    }
  }
  return { walk, left, bottom, width, height, free };
}

function nearestFree(grid, [x, y], most = 8) {
  const column = Math.round((x - grid.left) / CELL);
  const row = Math.round((y - grid.bottom) / CELL);
  for (let ring = 0; ring <= most; ring++) {
    for (let j = row - ring; j <= row + ring; j++) {
      for (let i = column - ring; i <= column + ring; i++) {
        const inside = i >= 0 && j >= 0 && i < grid.width && j < grid.height;
        if (inside && grid.free[j * grid.width + i]) return j * grid.width + i;
      }
    }
  }
  return -1;
}

/** A list of spots from one place to another, through the doors, or null when there is no way. */
export function findPath(grid, from, to) {
  if (contains(grid.walk, to) && seesClearly(grid.walk, from, to)) return [to];
  const start = nearestFree(grid, from);
  const end = nearestFree(grid, to);
  if (start < 0 || end < 0) return null;

  const before = new Int32Array(grid.free.length).fill(-1);
  before[end] = end;
  const queue = [end];
  for (let at = 0; at < queue.length && before[start] < 0; at++) {
    const cell = queue[at];
    const column = cell % grid.width;
    for (const [next, allowed] of [
      [cell - 1, column > 0],
      [cell + 1, column < grid.width - 1],
      [cell - grid.width, cell >= grid.width],
      [cell + grid.width, cell < grid.free.length - grid.width],
    ]) {
      if (allowed && grid.free[next] && before[next] < 0) {
        before[next] = cell;
        queue.push(next);
      }
    }
  }
  if (before[start] < 0) return null;

  const spots = [];
  for (let cell = start; cell !== end; cell = before[cell]) spots.push(spotOf(grid, cell));
  spots.push(contains(grid.walk, to) ? to : spotOf(grid, end));
  return straighten(grid.walk, from, spots);
}

const spotOf = (grid, cell) => [
  grid.left + (cell % grid.width) * CELL,
  grid.bottom + Math.floor(cell / grid.width) * CELL,
];

/** Leave out every corner that is not needed, so the walk looks natural. */
function straighten(walk, from, spots) {
  const path = [];
  let here = from;
  let at = 0;
  while (at < spots.length) {
    let far = at;
    for (let next = at; next < spots.length; next += 2) {
      if (seesClearly(walk, here, spots[next])) far = next;
    }
    if (seesClearly(walk, here, spots[spots.length - 1])) far = spots.length - 1;
    here = spots[far];
    path.push(here);
    at = far + 1;
  }
  return path;
}
