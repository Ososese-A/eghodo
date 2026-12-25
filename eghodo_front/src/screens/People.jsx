import { Problem } from "../components/Notice";
import { api } from "../utils/api_action";
import { asTime } from "../utils/format_action";
import { useLoad, useTask } from "../utils/use_load";

export default function People() {
  const { data: people, error, load } = useLoad("/leads");
  const { busy, error: failed, run } = useTask();

  if (!people) return error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Loading…</p>;

  const forget = (person) =>
    window.confirm(`Delete everything about ${person.name}? This cannot be undone.`) &&
    run(async () => {
      await api(`/leads/${person.id}`, { method: "DELETE" });
      await load();
    });

  return (
    <>
      <h1>Interested people</h1>
      <p className="lead">
        {people.length
          ? "They asked to be contacted. Delete someone when they ask you to forget them."
          : "When someone leaves their number on a walkthrough, they appear here and you get an email."}
      </p>
      <Problem>{failed}</Problem>
      <ul className="people">
        {people.map((person) => (
          <li key={person.id}>
            <div>
              <strong>{person.name}</strong>
              <span>
                {person.house}, {asTime(person.created_at)}
              </span>
              {person.message && <p>{person.message}</p>}
            </div>
            <div className="actions">
              {person.phone && <a href={`tel:${person.phone}`}>{person.phone}</a>}
              {person.phone && (
                <a href={`https://wa.me/${person.phone.replace(/\D/g, "")}`} target="_blank" rel="noreferrer">
                  WhatsApp
                </a>
              )}
              {person.email && <a href={`mailto:${person.email}`}>{person.email}</a>}
              <button type="button" className="link" disabled={busy} onClick={() => forget(person)}>
                Delete
              </button>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
