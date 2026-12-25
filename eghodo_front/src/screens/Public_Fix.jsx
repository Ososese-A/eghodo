import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import Field from "../components/Field";
import Floor_Choice from "../components/Floor_Choice";
import Floor_Plan from "../components/Floor_Plan";
import { Problem } from "../components/Notice";
import { Photo_Button, STATUS } from "../components/house/Snags_Tab";
import { api, upload } from "../utils/api_action";
import { asDay, plural } from "../utils/format_action";
import { useLoad, useTask } from "../utils/use_load";

/** What a contractor sees: only their own snags, on the plan, with a button to say it is fixed. */
export default function Public_Fix() {
  const { token } = useParams();
  const { data: list, error, load, setData } = useLoad(`/public/fixes/${token}`);
  const [number, setNumber] = useState(0);

  useEffect(() => {
    if (list) document.title = `Snags at ${list.house}`;
  }, [list]);

  if (!list) {
    return <main className="narrow">{error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Loading…</p>}</main>;
  }
  const snags = list.snags.map((snag, index) => ({ ...snag, number: index + 1 }));
  const left = snags.filter((snag) => snag.status === "open").length;
  const put = (next) => setData((old) => ({ ...old, snags: old.snags.map((snag) => (snag.id === next.id ? next : snag)) }));

  return (
    <div className="public">
      <header>
        <strong>{list.company}</strong>
        <span>For {list.assignee}</span>
      </header>
      <main className="fixes">
        <h1>{list.house}</h1>
        <p className="lead">{left ? `${plural(left, "snag")} to fix.` : "Everything is fixed. Thank you."}</p>
        {list.storeys.length > 0 && (
          <>
            <Floor_Choice storeys={list.storeys} value={number} onChange={setNumber} />
            <Floor_Plan storey={list.storeys[number]} marks={snags.filter((snag) => snag.storey === number && snag.place)} />
          </>
        )}
        <ol>
          {snags.map((snag) => (
            <Fix key={snag.id} snag={snag} token={token} onChange={put} />
          ))}
        </ol>
      </main>
    </div>
  );
}

function Fix({ snag, token, onChange }) {
  const { busy, error, fields, run } = useTask();
  const path = `/public/fixes/${token}/${snag.id}`;
  const submit = (event) => {
    event.preventDefault();
    const comment = new FormData(event.currentTarget).get("comment");
    run(async () => onChange((await api(path, { method: "POST", body: { fixed: true, comment } })).data));
  };
  return (
    <li className={snag.severity}>
      <h2>
        <span className="snag_number">{snag.number}</span> {snag.text}
      </h2>
      <p>{[snag.plot, snag.room_name, snag.due && `by ${asDay(snag.due)}`, STATUS[snag.status]].filter(Boolean).join(", ")}</p>
      {snag.steps?.length > 0 && (
        <ol>
          {snag.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      )}
      {snag.photos.length > 0 && (
        <div className="photos">
          {snag.photos.map((photo) => (
            <img key={photo} src={photo} alt={`Photo of: ${snag.text}`} loading="lazy" />
          ))}
        </div>
      )}
      {snag.status === "open" && (
        <form onSubmit={submit}>
          <Field label="Comment" name="comment" maxLength={500} />
          <div className="actions">
            <Photo_Button
              label="Add a photo"
              disabled={busy}
              onPick={(photo) => run(async () => onChange((await upload(`${path}/photos`, [["photo", photo]])).data))}
            />
            <button type="submit" className="main" disabled={busy}>
              It is fixed
            </button>
          </div>
        </form>
      )}
      <Problem>{fields.photo || error}</Problem>
    </li>
  );
}
