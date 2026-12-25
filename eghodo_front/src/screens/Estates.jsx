import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import Field from "../components/Field";
import { Problem } from "../components/Notice";
import { api } from "../utils/api_action";
import { useLoad, useTask } from "../utils/use_load";

export const STATUS = {
  empty: "Needs a drawing",
  reading: "Reading the drawing",
  check: "Check the plan",
  building: "Building the walkthrough",
  ready: "Walkthrough ready",
  failed: "Needs attention",
};

export default function Estates() {
  const { data: estates, error, load } = useLoad("/projects");
  const [adding, setAdding] = useState(false);

  if (!estates) return error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Loading…</p>;
  const first = !estates.length;

  return (
    <>
      <div className="page_head">
        <h1>{first ? "Add your first estate" : "Estates"}</h1>
        {!first && (
          <button type="button" className="main" onClick={() => setAdding(!adding)}>
            Add estate
          </button>
        )}
      </div>
      {first && <p className="lead">Then add each house type once. Every plot of that type can be scanned against it.</p>}
      {(first || adding) && (
        <New_Estate
          onDone={() => {
            setAdding(false);
            load();
          }}
        />
      )}
      {estates.map((estate) => (
        <Estate key={estate.id} estate={estate} onChange={load} />
      ))}
    </>
  );
}

function New_Estate({ onDone }) {
  const { busy, error, fields, run } = useTask();
  async function submit(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    if (await run(() => api("/projects", { method: "POST", body }))) onDone();
  }
  return (
    <form className="row_form" onSubmit={submit} noValidate>
      <Field label="Estate name" name="name" error={fields.name} autoFocus />
      <Field label="Location" name="place" placeholder="Lekki, Lagos" />
      <button type="submit" className="main" disabled={busy}>
        Save estate
      </button>
      <Problem>{error}</Problem>
    </form>
  );
}

function Estate({ estate, onChange }) {
  const goTo = useNavigate();
  const { busy, error, fields, run } = useTask();

  async function addHouse(event) {
    event.preventDefault();
    const name = new FormData(event.currentTarget).get("name");
    const answer = await run(() => api("/houses", { method: "POST", body: { name, project: estate.id } }));
    if (answer) goTo(`/houses/${answer.data.id}`);
  }
  async function remove() {
    if (await run(() => api(`/projects/${estate.id}`, { method: "DELETE" }))) onChange();
  }

  return (
    <section className="estate">
      <h2>
        {estate.name} {estate.place && <span>{estate.place}</span>}
      </h2>
      <ul>
        {estate.houses.map((house) => (
          <li key={house.id}>
            <Link to={`/houses/${house.id}`}>
              <strong>{house.name}</strong>
              <span className={house.status === "failed" ? "problem" : ""}>
                {house.public ? "Buyers can walk through it" : STATUS[house.status]}
              </span>
            </Link>
          </li>
        ))}
        <li>
          <form onSubmit={addHouse} noValidate>
            <Field label="Add a house type" name="name" placeholder="3 bedroom terrace" error={fields.name} />
            <button type="submit" disabled={busy}>
              Add
            </button>
          </form>
        </li>
      </ul>
      {!estate.houses.length && (
        <button type="button" className="link" onClick={remove}>
          Delete this estate
        </button>
      )}
      <Problem>{error}</Problem>
    </section>
  );
}
