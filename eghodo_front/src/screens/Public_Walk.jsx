import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import Field from "../components/Field";
import { Problem } from "../components/Notice";
import Walkthrough from "../components/Walkthrough";
import { api } from "../utils/api_action";
import { asArea, asSize } from "../utils/format_action";
import { useLoad, useTask } from "../utils/use_load";

/** What a buyer sees. No login, and the house comes first. */
export default function Public_Walk() {
  const { token } = useParams();
  const { data: house, error, load } = useLoad(`/public/houses/${token}`);

  useEffect(() => {
    if (house) document.title = `${house.name}, ${house.company}`;
  }, [house]);

  if (!house) {
    return <main className="narrow">{error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Opening the house…</p>}</main>;
  }
  const rooms = house.storeys.flatMap((storey) => storey.rooms);

  return (
    <div className="public">
      <header>
        <strong>{house.company}</strong>
        <span>{[house.estate, house.place].filter(Boolean).join(", ")}</span>
        <a href="#contact" className="button">
          Ask about it
        </a>
      </header>
      <main>
        <Walkthrough files={house.walkthrough} fallback={house.video && <video src={house.video} controls playsInline autoPlay muted />} />
        <div className="public_parts">
          <section>
            <h1>{house.name}</h1>
            {house.about?.headline && <h2>{house.about.headline}</h2>}
            {house.about?.text.split("\n\n").map((text) => <p key={text}>{text}</p>)}
            {house.video && <video src={house.video} controls playsInline preload="metadata" />}
            {house.storeys.map((storey) => (
              <div key={storey.name} className="rooms">
                <h3>{storey.name}</h3>
                <dl>
                  {storey.rooms.map((room) => (
                    <div key={room.id}>
                      <dt>{room.name}</dt>
                      <dd>{asSize(room)}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
            <p className="help">
              {asArea(rooms.reduce((sum, room) => sum + room.area, 0))} of rooms, measured from the drawing. Colours, furniture and garden are
              an artist's impression.
            </p>
          </section>
          <Contact token={token} house={house} />
        </div>
      </main>
    </div>
  );
}

function Contact({ token, house }) {
  const { busy, error, fields, run } = useTask();
  const [sent, setSent] = useState(false);

  const submit = (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = { ...Object.fromEntries(form), agreed: form.has("agreed") };
    run(async () => {
      await api(`/public/houses/${token}/leads`, { method: "POST", body });
      setSent(true);
    });
  };

  return (
    <section id="contact" className="contact">
      <h2>Ask {house.company}</h2>
      {house.phone && (
        <a
          className="button"
          href={`https://wa.me/${house.phone.replace(/\D/g, "")}?text=${encodeURIComponent(`Hello, I walked through ${house.name} and want to know more.`)}`}
          target="_blank"
          rel="noreferrer"
        >
          Write on WhatsApp
        </a>
      )}
      {sent ? (
        <p role="status">Thank you. {house.company} will contact you.</p>
      ) : (
        <form onSubmit={submit} noValidate>
          <Field label="Name" name="name" autoComplete="name" error={fields.name} />
          <Field label="Phone, with country code" name="phone" type="tel" autoComplete="tel" placeholder="+44 7700 900123" error={fields.phone} />
          <Field label="Email" name="email" type="email" autoComplete="email" error={fields.email} />
          <Field label="Message" name="message" as="textarea" rows={3} maxLength={1000} />
          <label className="tick">
            <input type="checkbox" name="agreed" />
            {house.company} may keep these details to contact me about this house. I can ask them to delete everything.
          </label>
          {fields.agreed && <Problem>{fields.agreed}</Problem>}
          <Problem>{error}</Problem>
          <button type="submit" className="main" disabled={busy}>
            Contact me
          </button>
        </form>
      )}
    </section>
  );
}
