import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api, upload } from "../../utils/api_action";
import { asMoney, asPart, asTime, plural } from "../../utils/format_action";
import { useLoad, useRepeat, useTask } from "../../utils/use_load";
import Heat_Viewer, { COLOURS } from "../../viewer/Heat_Viewer";
import Field from "../Field";
import Floor_Choice from "../Floor_Choice";
import { Problem, Working } from "../Notice";
import Pay_Button from "../Pay_Button";

const BUSY = new Set(["uploading", "waiting", "working"]);

export default function Scans_Tab({ house }) {
  const { data: scans, error, load } = useLoad(`/houses/${house.id}/scans`);
  useRepeat(load, Boolean(scans?.some((scan) => BUSY.has(scan.status))), 2000);

  if (!house.plan) {
    return (
      <p className="lead">
        <Link to={`/houses/${house.id}/plan`}>Add the drawing</Link> first. A scan is checked against it.
      </p>
    );
  }
  if (!scans) return error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Loading…</p>;
  return (
    <>
      <New_Scan house={house} onDone={load} />
      {scans.map((scan) => (
        <Scan key={scan.id} scan={scan} house={house} load={load} />
      ))}
    </>
  );
}

function New_Scan({ house, onDone }) {
  const { data: settings, load } = useLoad("/settings");
  const [part, setPart] = useState(0);
  const { busy, error, fields, run } = useTask();
  const form = useRef(null);

  const submit = (event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    run(async () => {
      await upload(
        `/houses/${house.id}/scans`,
        ["plot", "tolerance_mm", "scan"].map((name) => [name, data.get(name)]),
        setPart,
      );
      form.current?.reset();
      await Promise.all([onDone(), load()]);
    });
  };

  return (
    <section className="new_scan">
      <h2>Check a finished house</h2>
      <p>
        Send the laser scan of one plot. Eghodo lays it over the drawing and lists every wall, floor, door and window that is not where it
        should be.{" "}
        {settings && (settings.free_scan ? "Your first scan is free." : `Each scan costs ${asMoney(settings.price_scan)}.`)}
      </p>
      {house.plan.source === "dxf" && (
        <p>
          A floor plan does not show how high doors and windows are. <Link to={`/houses/${house.id}/plan`}>Correct their heights</Link> first,
          or a window that is right may be called wrong.
        </p>
      )}
      <form ref={form} className="row_form" onSubmit={submit} noValidate>
        <Field label="Plot" name="plot" placeholder="Plot 12" maxLength={60} />
        <Field
          key={settings?.tolerance_mm}
          label="Tolerance, mm"
          name="tolerance_mm"
          type="number"
          min="3"
          max="100"
          defaultValue={settings?.tolerance_mm ?? 10}
          error={fields.tolerance_mm}
        />
        <Field label="Scan, as .laz, .las or .ply" name="scan" type="file" accept=".laz,.las,.ply" error={fields.scan} />
        <button type="submit" className="main" disabled={busy}>
          Check this scan
        </button>
      </form>
      {busy && <Working part={part}>{part < 1 ? "Sending the scan" : "Almost there"}</Working>}
      <Problem>{error}</Problem>
    </section>
  );
}

function Scan({ scan, house, load }) {
  const { busy, error, run } = useTask();
  const [search] = useSearchParams();
  const [open, setOpen] = useState(search.get("scan") === scan.id);
  const remove = () =>
    window.confirm("Delete this scan and its snags? This cannot be undone.") &&
    run(async () => {
      await api(`/scans/${scan.id}`, { method: "DELETE" });
      await load();
    });

  return (
    <article className="scan">
      <h3>
        {scan.plot || scan.name} <span>{asTime(scan.created_at)}</span>
      </h3>
      {BUSY.has(scan.status) && <Working>{scan.step || "Waiting"}</Working>}
      {scan.status === "needs_payment" && (
        <>
          <p>The scan is here. It is checked as soon as you have paid.</p>
          <Pay_Button kind="scan" target={scan.id} price={scan.price} onPaid={load} />
        </>
      )}
      {scan.status === "failed" && (
        <>
          <Problem>{scan.error}</Problem>
          <Matching_Points scan={scan} onDone={load} />
        </>
      )}
      {scan.status === "done" && <Result scan={scan} house={house} open={open} setOpen={setOpen} />}
      {!BUSY.has(scan.status) && (
        <button type="button" className="link" disabled={busy} onClick={remove}>
          Delete this scan
        </button>
      )}
      <Problem>{error}</Problem>
    </article>
  );
}

function Result({ scan, house, open, setOpen }) {
  const { summary } = scan;
  return (
    <>
      <p>
        The scan covers {asPart(summary.scanned)} of the walls, floors and ceilings. {asPart(summary.within)} of its points are within{" "}
        {summary.tolerance_mm} mm of the drawing.
      </p>
      {summary.not_scanned.length > 0 && <p>Not fully scanned, so not fully checked: {summary.not_scanned.join(", ")}.</p>}
      {summary.unsure && (
        <p className="problem">
          The scan also fits the drawing in another position. Check one snag on site before you trust the rest.
        </p>
      )}
      <div className="actions">
        <Link className="button main" to={`/houses/${house.id}/snags?scan=${scan.id}`}>
          See the snags
        </Link>
        <button type="button" onClick={() => setOpen(!open)}>
          {open ? "Hide the scan" : "Look at the scan in 3D"}
        </button>
      </div>
      {open && <Heat scan={scan} storeys={house.plan.storeys} />}
    </>
  );
}

function Heat({ scan, storeys }) {
  const box = useRef(null);
  const viewer = useRef(null);
  const [number, setNumber] = useState(0);
  const [state, setState] = useState("loading");
  const files = useRef({ about: scan.heat_about, points: scan.heat });

  useEffect(() => {
    let current = true;
    let heat;
    try {
      heat = new Heat_Viewer(box.current);
    } catch {
      setState("failed");
      return undefined;
    }
    viewer.current = heat;
    heat.load(files.current, scan.summary.tolerance_mm).then(
      () => current && setState("ready"),
      () => current && setState("failed"),
    );
    return () => {
      current = false;
      heat.dispose();
    };
  }, [scan.id, scan.summary.tolerance_mm]);

  useEffect(() => {
    if (state === "ready") viewer.current.showStorey(storeys[number]);
  }, [state, number, storeys]);

  const shades = COLOURS.slice(2).map(([, colour]) => colour);
  return (
    <figure className="heat">
      <Floor_Choice storeys={storeys} value={number} onChange={setNumber} />
      <div className="view" ref={box} />
      {state === "loading" && <Working>Opening the scan</Working>}
      {state === "failed" && <Problem>This browser cannot show the scan.</Problem>}
      <figcaption>
        <span>
          <i style={{ background: COLOURS[0][1] }} /> within {scan.summary.tolerance_mm} mm
        </span>
        <span>
          <i className="ramp" style={{ background: `linear-gradient(90deg, ${shades.join(", ")})` }} /> up to {scan.summary.tolerance_mm * 5} mm
          off and more
        </span>
      </figcaption>
    </figure>
  );
}

const EMPTY_PAIR = { scan: "", model: "" };
const toNumbers = (text) => text.split(/[\s,;]+/).filter(Boolean).map(Number);

/** For a scan that does not find its own place, for example of a house that is the same on both sides. */
function Matching_Points({ scan, onDone }) {
  const [pairs, setPairs] = useState([EMPTY_PAIR, EMPTY_PAIR, EMPTY_PAIR]);
  const { busy, error, fields, run } = useTask();

  const submit = (event) => {
    event.preventDefault();
    const filled = pairs.filter((pair) => pair.scan || pair.model);
    const body = filled.length ? { pairs: filled.map((pair) => ({ scan: toNumbers(pair.scan), model: toNumbers(pair.model) })) } : {};
    run(async () => {
      await api(`/scans/${scan.id}/again`, { method: "POST", body });
      await onDone();
    });
  };
  const change = (index, side, value) => setPairs(pairs.map((pair, at) => (at === index ? { ...pair, [side]: value } : pair)));

  return (
    <details>
      <summary>Help it with matching points</summary>
      <p>Pick {plural(pairs.length, "corner")} in your scanning program, and give x, y and z in metres in the scan and in the drawing.</p>
      <form onSubmit={submit}>
        {pairs.map((pair, index) => (
          <div key={index} className="row_form">
            <Field label={`Corner ${index + 1} in the scan`} value={pair.scan} placeholder="412.3 -87.6 21.4" onChange={(event) => change(index, "scan", event.target.value)} />
            <Field label="In the drawing" value={pair.model} placeholder="0 0 0" onChange={(event) => change(index, "model", event.target.value)} />
          </div>
        ))}
        <Problem>{fields.pairs || error}</Problem>
        <button type="submit" disabled={busy}>
          Check again
        </button>
      </form>
    </details>
  );
}
