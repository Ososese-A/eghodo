/**
 * Makes a film of the house in the browser, from the same measured model as the walkthrough. It
 * draws every frame by itself, so the film is smooth even on a slow computer.
 */

import { BufferTarget, CanvasSource, getFirstEncodableVideoCodec, Mp4OutputFormat, Output, WebMOutputFormat } from "mediabunny";

import { asArea } from "../utils/format_action";

const WIDTH = 1280;
const HEIGHT = 720;
const FRAMES = 30;
const MOST_ROOMS = 8;
// This keeps a whole film near 14 MB, because WhatsApp refuses large ones.
const BITS = 2_600_000;
const WINE = "#542933";
const SMOKE = "#f6f5f3";
const FONT = '"Archivo Variable", Archivo, sans-serif';

const ease = (part) => part * part * (3 - 2 * part);

export function makeShots(about) {
  const rooms = about.views.filter((view) => view.area > 3).slice(0, MOST_ROOMS).map((view) => ({ kind: "room", view, seconds: 4.5 }));
  return [{ kind: "outside", seconds: 5 }, ...rooms, { kind: "end", seconds: 3.5 }];
}

async function chooseFormat() {
  const size = { width: WIDTH, height: HEIGHT, bitrate: BITS };
  if (!window.VideoEncoder) throw new Error("This browser cannot make films. Use Chrome or Edge.");
  // H.264 in an mp4 plays everywhere, also in WhatsApp.
  if (await getFirstEncodableVideoCodec(["avc"], size)) return { codec: "avc", ending: "mp4", type: "video/mp4" };
  const codec = await getFirstEncodableVideoCodec(["vp9", "vp8"], size);
  if (!codec) throw new Error("This browser cannot make films. Use Chrome or Edge.");
  return { codec, ending: "webm", type: "video/webm" };
}

/** Returns {blob, ending}. `onProgress` gets a number from 0 to 1, and `signal` stops the work. */
export async function makeFilm(viewer, words, { onProgress = () => {}, signal } = {}) {
  const { codec, ending, type } = await chooseFormat();
  const canvas = Object.assign(document.createElement("canvas"), { width: WIDTH, height: HEIGHT });
  const pen = canvas.getContext("2d");
  await document.fonts.load(`600 40px ${FONT}`);

  const target = new BufferTarget();
  const output = new Output({ format: ending === "mp4" ? new Mp4OutputFormat() : new WebMOutputFormat(), target });
  const source = new CanvasSource(canvas, { codec, bitrate: BITS });
  output.addVideoTrack(source, { frameRate: FRAMES });
  await output.start();

  const shots = makeShots(viewer.about);
  const total = shots.reduce((sum, shot) => sum + Math.round(shot.seconds * FRAMES), 0);
  let done = 0;
  viewer.startFilm(WIDTH, HEIGHT);
  try {
    for (const shot of shots) {
      const count = Math.round(shot.seconds * FRAMES);
      for (let frame = 0; frame < count; frame++) {
        signal?.throwIfAborted();
        drawFrame(viewer, pen, shot, frame / (count - 1), words);
        await source.add(done / FRAMES, 1 / FRAMES);
        done += 1;
        if (done % 10 === 0) {
          onProgress(done / total);
          // Let the page answer clicks, such as the one on Stop.
          await new Promise((resolve) => setTimeout(resolve));
        }
      }
    }
    await output.finalize();
  } catch (error) {
    await output.cancel().catch(() => {});
    throw error;
  } finally {
    viewer.endFilm();
  }
  return { blob: new Blob([target.buffer], { type }), ending };
}

export function drawFrame(viewer, pen, shot, part, words) {
  if (shot.kind === "end") {
    drawEnd(pen, words);
    return;
  }
  if (shot.kind === "outside") viewer.drawOutside(ease(part));
  else viewer.drawRoom(shot.view, ease(part));
  pen.drawImage(viewer.canvas, 0, 0, WIDTH, HEIGHT);

  const [title, line] =
    shot.kind === "outside" ? [words.house, words.estate] : [shot.view.name, asArea(shot.view.area)];
  const shown = Math.min(1, part * 8, (1 - part) * 8);
  pen.globalAlpha = shown;
  pen.fillStyle = WINE;
  pen.font = `650 38px ${FONT}`;
  const wide = Math.max(pen.measureText(title).width, 150) + 60;
  pen.fillRect(0, HEIGHT - 148, wide, line ? 96 : 68);
  pen.fillStyle = SMOKE;
  pen.fillText(title, 34, HEIGHT - 102);
  pen.font = `400 22px ${FONT}`;
  if (line) pen.fillText(line, 34, HEIGHT - 70);
  pen.globalAlpha = 1;

  pen.font = `400 16px ${FONT}`;
  pen.textAlign = "right";
  pen.fillStyle = "rgba(42, 26, 30, 0.75)";
  pen.fillText("Artist's impression", WIDTH - 23, HEIGHT - 23);
  pen.fillStyle = SMOKE;
  pen.fillText("Artist's impression", WIDTH - 24, HEIGHT - 24);
  pen.textAlign = "left";
}

function drawEnd(pen, words) {
  pen.fillStyle = WINE;
  pen.fillRect(0, 0, WIDTH, HEIGHT);
  pen.fillStyle = SMOKE;
  pen.font = `650 64px ${FONT}`;
  pen.fillText(words.house, 90, 330, WIDTH - 180);
  pen.font = `400 30px ${FONT}`;
  pen.fillText([words.estate, words.company].filter(Boolean).join(", "), 90, 388, WIDTH - 180);
  if (words.phone) pen.fillText(words.phone, 90, 434);
}
