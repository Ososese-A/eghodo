import { describe, expect, it } from "vitest";

import { colourOf } from "../src/viewer/Heat_Viewer";
import { contains, findPath, makeGrid, roomAt, seesClearly, step } from "../src/viewer/plan_action";

const box = (x1, y1, x2, y2) => [
  [x1, y1],
  [x2, y1],
  [x2, y2],
  [x1, y2],
];

// Two rooms of 4 by 4 metres with a wall between them, and a door of 1 metre at the top of it.
const HOUSE = [
  [
    [
      [0, 0],
      [3.9, 0],
      [3.9, 3],
      [4.1, 3],
      [4.1, 0],
      [8, 0],
      [8, 4],
      [0, 4],
    ],
  ],
];

describe("the flat plan", () => {
  it("leaves the holes out, such as a pillar", () => {
    const room = [[box(0, 0, 4, 4), box(1, 1, 2, 2)]];
    expect(contains(room, [3, 3])).toBe(true);
    expect(contains(room, [1.5, 1.5])).toBe(false);
    expect(contains(room, [5, 5])).toBe(false);
  });

  it("knows the room", () => {
    const storey = { rooms: [{ name: "Kitchen", polygon: [[box(0, 0, 3.9, 4)]] }] };
    expect(roomAt(storey, [1, 1]).name).toBe("Kitchen");
    expect(roomAt(storey, [6, 1])).toBe(null);
  });

  it("slides along a wall and never goes through it", () => {
    expect(step(HOUSE, [3.8, 1], [0.2, 0.2])).toEqual([3.8, 1.2]);
    expect(step(HOUSE, [0.1, 0.1], [-0.2, -0.2])).toEqual([0.1, 0.1]);
  });

  it("walks through the door to the other room", () => {
    const from = [1, 1];
    const path = findPath(makeGrid(HOUSE), from, [7, 1]);
    expect(path.at(-1)).toEqual([7, 1]);
    expect(path.length).toBeGreaterThan(1);
    expect(path.length).toBeLessThan(8);
    [from, ...path].slice(1).forEach((spot, index) => {
      expect(seesClearly(HOUSE, [from, ...path][index], spot)).toBe(true);
    });
  });

  it("says so when there is no way", () => {
    const apart = [[box(0, 0, 2, 2)], [box(5, 5, 7, 7)]];
    expect(findPath(makeGrid(apart), [1, 1], [6, 6])).toBe(null);
  });
});

describe("the scan colours", () => {
  it("stay grey inside the tolerance and end in wine", () => {
    expect(colourOf(0.5).getHexString()).toBe("b8afa8");
    expect(colourOf(1.2).getHexString()).not.toBe("b8afa8");
    expect(colourOf(5).getHexString()).toBe("542933");
    expect(colourOf(50).getHexString()).toBe("542933");
  });
});
