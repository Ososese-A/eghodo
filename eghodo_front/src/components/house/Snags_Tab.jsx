import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api, download, upload } from "../../utils/api_action";
import { asTime, plural } from "../../utils/format_action";
import { useLoad, useRepeat, useTask } from "../../utils/use_load";
import Field from "../Field";
import Floor_Choice from "../Floor_Choice";
import Floor_Plan from "../Floor_Plan";
import { Problem } from "../Notice";

export const STATUS = { open: "Open", fixed: "Fixed, check it", accepted: "Accepted" };
const SHOWN = [
  ["todo", "To do"],
  ["accepted", "Accepted"],
  ["all", "All"],
];
const isShown = (snag, which) => which === "all" || (snag.status === "accepted") === (which === "accepted");

export default function Snags_Tab({ house }) {
  const [search, setSearch] = useSearchParams();
  const scan = search.get("scan");
  const query = scan ? `?scan=${scan}` : "";
  const { data: snags, error, load, setData } = useLoad(`/houses/${house.id}/snags${query}`);
  const { error: failed, run } = useTask();
  const [chosen, setChosen] = useState(null);
  const [number, setNumber] = useState(0);
  const [which, setWhich] = useState("todo");
  const [adding, setAdding] = useState(null);
  useRepeat(load, Boolean(snags?.some((snag) => snag.sorting)), 2500);

  // The number of a snag is its place in the whole list, so it is the same in the PDF.
  const numbered = useMemo(() => (snags || []).map((snag, index) => ({ ...snag, number: index + 1 })), [snags]);
  if (!snags) return error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Loading…</p>;

  const shown = numbered.filter((snag) => isShown(snag, which));
  const storeys = house.plan?.storeys || [];
  const storey = storeys[number];
  const put = (next) => setData((old) => old.map((snag) => (snag.id === next.id ? next : snag)));
  const open = (id) => {
    const snag = numbered.find((item) => item.id === id);
    setChosen(id === chosen ? null : id);
    if (snag?.storey != null) setNumber(snag.storey);
  };

  return (
    <>
      <div className="snag_bar">
        <div className="choice" role="group" aria-label="Which snags">
          {SHOWN.map(([key, label]) => (
            <button key={key} type="button" aria-pressed={which === key} onClick={() => setWhich(key)}>
              {label}
            </button>
          ))}
        </div>
        <div className="actions">
          {scan && (
            <button type="button" className="link" onClick={() => setSearch({})}>
              Show all plots
            </button>
          )}
          <button type="button" onClick={() => run(() => download(`/houses/${house.id}/report.pdf${query}`, `${house.name} snags.pdf`))}>
            PDF report
          </button>
          <button type="button" onClick={() => run(() => download(`/houses/${house.id}/report.csv${query}`, `${house.name} snags.csv`))}>
            Spreadsheet
          </button>
          <button type="button" className="main" onClick={() => setAdding(adding ? null : { place: null })}>
            Add a snag
          </button>
        </div>
      </div>
      <Problem>{failed}</Problem>
      <div className="snags">
        {storey && (
          <div className="snag_plan">
            <Floor_Choice storeys={storeys} value={number} onChange={setNumber} />
            <Floor_Plan
              storey={storey}
              marks={shown.filter((snag) => snag.storey === number && snag.place)}
              markId={chosen}
              onMark={open}
              onSpot={adding ? (place) => setAdding({ place, storey: number }) : undefined}
            >
              {adding?.place && adding.storey === number && (
                <circle className="new_mark" cx={adding.place[0]} cy={-adding.place[1]} r="0.2" />
              )}
            </Floor_Plan>
          </div>
        )}
        <div className="snag_list">
          {adding && (
            <New_Snag
              house={house}
              scan={scan}
              spot={adding}
              hasPlan={Boolean(storey)}
              onDone={() => {
                setAdding(null);
                load();
              }}
            />
          )}
          {!shown.length && !adding && (
            <p className="lead">
              {snags.length ? "Nothing left here." : "No snags yet. Add one yourself, or "}
              {!snags.length && <Link to={`/houses/${house.id}/scans`}>check a site scan</Link>}
            </p>
          )}
          <ol>
            {shown.map((snag) => (
              <li key={snag.id} className={snag.severity}>
                <button type="button" className="snag_line" aria-expanded={chosen === snag.id} onClick={() => open(snag.id)}>
                  <span className="snag_number">{snag.number}</span>
                  <span>
                    <strong>{snag.text}</strong>
                    <span>
                      {snag.sorting
                        ? "The AI is sorting this note"
                        : [snag.plot, snag.severity, STATUS[snag.status], snag.assignee].filter(Boolean).join(", ")}
                    </span>
                  </span>
                </button>
                {chosen === snag.id && (
                  <Snag_Details
                    snag={snag}
                    house={house}
                    onChange={put}
                    onDelete={() => {
                      setChosen(null);
                      load();
                    }}
                  />
                )}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </>
  );
}

function New_Snag({ house, scan, spot, hasPlan, onDone }) {
  const { busy, error, fields, run } = useTask();
  const [photo, setPhoto] = useState(null);
  const submit = (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    run(async () => {
      const body = { note: form.get("note"), plot: form.get("plot"), scan, place: spot.place, storey: spot.storey };
      const { data } = await api(`/houses/${house.id}/snags`, { method: "POST", body });
      if (photo) await upload(`/snags/${data.id}/photos`, [["photo", photo]]);
      onDone();
    });
  };
  return (
    <form className="new_snag" onSubmit={submit} noValidate>
      <Field label="What is wrong?" name="note" as="textarea" rows={3} error={fields.note} autoFocus maxLength={600} />
      <Field label="Plot" name="plot" placeholder="Plot 12" maxLength={60} />
      <Photo_Button label={photo ? photo.name : "Add a photo"} onPick={setPhoto} />
      {hasPlan && <p>{spot.place ? "The place is marked on the plan." : "Tap the plan to mark the place."}</p>}
      <Problem>{fields.photo || error}</Problem>
      <button type="submit" className="main" disabled={busy}>
        Save snag
      </button>
    </form>
  );
}

export function Photo_Button({ label, onPick, disabled }) {
  return (
    <label className={`button ${disabled ? "disabled" : ""}`}>
      {label}
      <input
        type="file"
        className="hidden"
        accept="image/jpeg,image/png,image/webp"
        disabled={disabled}
        onChange={(event) => {
          if (event.target.files[0]) onPick(event.target.files[0]);
          event.target.value = "";
        }}
      />
    </label>
  );
}

function Snag_Details({ snag, house, onChange, onDelete }) {
  const { busy, error, fields, run } = useTask();
  const [link, setLink] = useState("");
  const change = (body) => run(async () => onChange((await api(`/snags/${snag.id}`, { method: "PATCH", body })).data));

  const submit = (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    change(Object.fromEntries(new FormData(form))).then(() => {
      if (form.comment) form.comment.value = "";
    });
  };
  const share = () =>
    run(async () => {
      const { data } = await api(`/houses/${house.id}/links`, { method: "POST", body: { assignee: snag.assignee } });
      setLink(data.url);
    });
  const remove = () =>
    window.confirm("Delete this snag? This cannot be undone.") &&
    run(async () => {
      await api(`/snags/${snag.id}`, { method: "DELETE" });
      onDelete();
    });

  return (
    <div className="snag_details">
      {snag.note && snag.note !== snag.text && <p>{snag.note}</p>}
      {snag.steps?.length > 0 && (
        <>
          <h4>How to fix it</h4>
          <ol>
            {snag.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        </>
      )}
      {snag.photos.length > 0 && (
        <div className="photos">
          {snag.photos.map((photo) => (
            <a key={photo} href={photo} target="_blank" rel="noreferrer">
              <img src={photo} alt={`Photo of: ${snag.text}`} loading="lazy" />
            </a>
          ))}
        </div>
      )}
      <form key={`${snag.assignee}${snag.due}${snag.severity}`} onSubmit={submit} noValidate>
        <div className="row_form">
          <Field label="Who fixes it" name="assignee" defaultValue={snag.assignee} maxLength={80} />
          <Field label="By" name="due" type="date" defaultValue={snag.due} error={fields.due} />
          <Field label="How serious" name="severity" as="select" defaultValue={snag.severity}>
            <option value="critical">Critical</option>
            <option value="major">Major</option>
            <option value="minor">Minor</option>
          </Field>
        </div>
        <Field label="Comment" name="comment" maxLength={500} />
        <div className="actions">
          <button type="submit" className="main" disabled={busy}>
            Save
          </button>
          {snag.status !== "accepted" && (
            <button type="button" disabled={busy} onClick={() => change({ status: "accepted" })}>
              Accept the fix
            </button>
          )}
          {snag.status !== "open" && (
            <button type="button" disabled={busy} onClick={() => change({ status: "open" })}>
              Open it again
            </button>
          )}
          <Photo_Button
            label="Add a photo"
            disabled={busy}
            onPick={(photo) => run(async () => onChange((await upload(`/snags/${snag.id}/photos`, [["photo", photo]])).data))}
          />
        </div>
      </form>
      <Problem>{fields.photo || error}</Problem>
      {snag.assignee && (
        <p>
          {link ? (
            <>
              <a href={link} target="_blank" rel="noreferrer">
                {link}
              </a>{" "}
              <a href={`https://wa.me/?text=${encodeURIComponent(`Snags for ${snag.assignee} at ${house.name}: ${link}`)}`} target="_blank" rel="noreferrer">
                Send on WhatsApp
              </a>
            </>
          ) : (
            <button type="button" className="link" disabled={busy} onClick={share}>
              Make a link for {snag.assignee}
            </button>
          )}
        </p>
      )}
      <details>
        <summary>{plural(snag.history.length, "change")} so far</summary>
        <ul className="history">
          {snag.history.map((line) => (
            <li key={line.at + line.text}>
              {asTime(line.at)}, {line.who}: {line.text}
            </li>
          ))}
        </ul>
        <button type="button" className="link" disabled={busy} onClick={remove}>
          Delete this snag
        </button>
      </details>
    </div>
  );
}
