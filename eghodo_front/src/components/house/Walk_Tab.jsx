import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { api, saveFile, upload } from "../../utils/api_action";
import { useLoad, useRepeat, useTask } from "../../utils/use_load";
import { makeFilm } from "../../viewer/film_action";
import Field from "../Field";
import { Problem, Working } from "../Notice";
import Pay_Button from "../Pay_Button";
import Walkthrough from "../Walkthrough";

export default function Walk_Tab({ house, setHouse, load }) {
  const [viewer, setViewer] = useState(null);

  if (!house.walkthrough) {
    return house.status === "building" ? null : (
      <p className="lead">
        <Link to={`/houses/${house.id}/plan`}>{house.plan ? "Check and approve the plan" : "Add the drawing"}</Link> first. Then you can
        walk through the house here.
      </p>
    );
  }
  return (
    <>
      <Walkthrough files={house.walkthrough} onReady={setViewer} />
      <div className="walk_parts">
        <Share house={house} setHouse={setHouse} load={load} />
        <Buyer_Text house={house} setHouse={setHouse} />
        <Film house={house} setHouse={setHouse} viewer={viewer} />
        <Mood_Films house={house} viewer={viewer} />
      </div>
    </>
  );
}

function Share({ house, setHouse, load }) {
  const { busy, error, run } = useTask();
  const [copied, setCopied] = useState("");
  const url = `${window.location.origin}/w/${house.token}`;
  const code = `<iframe src="${url}" width="100%" height="600" style="border:0" allow="fullscreen" title="${house.name.replace(/["<>&]/g, "")}"></iframe>`;

  const change = (path, options) => run(async () => setHouse((await api(`/houses/${house.id}${path}`, options)).data));
  const copy = async (what, text) => {
    await navigator.clipboard.writeText(text);
    setCopied(what);
  };

  return (
    <section>
      <h2>Share it with buyers</h2>
      {!house.paid && (
        <>
          <p>You pay once for this house type. After that you can share it with as many buyers as you like.</p>
          <Pay_Button kind="walkthrough" target={house.id} price={house.price} onPaid={load} />
        </>
      )}
      {house.paid && !house.public && (
        <>
          <p>Anyone with the link can walk through the house and leave their number.</p>
          <button type="button" className="main" disabled={busy} onClick={() => change("/publish", { method: "POST" })}>
            Open it to buyers
          </button>
        </>
      )}
      {house.public && (
        <>
          <p>
            <a href={url} target="_blank" rel="noreferrer">
              {url}
            </a>
          </p>
          <p>Opened {house.visits} times.</p>
          <div className="actions">
            <button type="button" onClick={() => copy("link", url)}>
              {copied === "link" ? "Copied" : "Copy link"}
            </button>
            <a className="button" href={`https://wa.me/?text=${encodeURIComponent(`Walk through ${house.name}: ${url}`)}`} target="_blank" rel="noreferrer">
              Send on WhatsApp
            </a>
            <button type="button" onClick={() => copy("code", code)}>
              {copied === "code" ? "Copied" : "Copy code for your website"}
            </button>
            <button type="button" className="link" disabled={busy} onClick={() => change("", { method: "PATCH", body: { public: false } })}>
              Close it
            </button>
          </div>
        </>
      )}
      <Problem>{error}</Problem>
    </section>
  );
}

function Buyer_Text({ house, setHouse }) {
  const { busy, error, run } = useTask();
  const [saved, setSaved] = useState(false);
  const about = house.about || { headline: "", text: "" };

  const submit = (event) => {
    event.preventDefault();
    const body = { about: Object.fromEntries(new FormData(event.currentTarget)) };
    setSaved(false);
    run(async () => {
      setHouse((await api(`/houses/${house.id}`, { method: "PATCH", body })).data);
      setSaved(true);
    });
  };
  const write = () => run(async () => setHouse((await api(`/houses/${house.id}/text`, { method: "POST" })).data));

  return (
    <section>
      <h2>Text for buyers</h2>
      <form key={about.headline + about.text} onSubmit={submit}>
        <Field label="Headline" name="headline" defaultValue={about.headline} maxLength={90} />
        <Field label="Text" name="text" as="textarea" rows={6} defaultValue={about.text} maxLength={1500} />
        {house.writing ? (
          <Working>The AI is writing. The offline one can take a few minutes.</Working>
        ) : (
          <div className="actions">
            <button type="submit" className="main" disabled={busy}>
              Save text
            </button>
            <button type="button" disabled={busy} onClick={write}>
              Let the AI write it
            </button>
            {saved && <span role="status">Saved</span>}
          </div>
        )}
      </form>
      <Problem>{error || house.writing_error}</Problem>
    </section>
  );
}

function Film({ house, setHouse, viewer }) {
  const { busy, error, run } = useTask();
  const [part, setPart] = useState(0);
  const [sending, setSending] = useState(false);
  const stop = useRef(null);
  const { data: settings } = useLoad("/settings");
  const { data: estates } = useLoad("/projects");
  const estate = estates?.find((item) => item.id === house.project);

  useEffect(() => () => stop.current?.abort(), []);

  const make = () =>
    run(async () => {
      stop.current = new AbortController();
      setPart(0);
      const words = {
        house: house.name,
        estate: [estate?.name, estate?.place].filter(Boolean).join(", "),
        company: settings?.company,
        phone: settings?.phone,
      };
      try {
        const film = await makeFilm(viewer, words, { onProgress: setPart, signal: stop.current.signal });
        setSending(true);
        const parts = [["video", film.blob, `film.${film.ending}`]];
        setHouse((await upload(`/houses/${house.id}/video`, parts, setPart)).data);
      } catch (problem) {
        if (problem.name !== "AbortError") throw problem;
      } finally {
        setSending(false);
      }
    });
  const save = () =>
    run(async () => saveFile(await (await fetch(house.video)).blob(), `${house.name}.${house.video.split(".").pop()}`));

  return (
    <section>
      <h2>Film</h2>
      <p>A film of about 45 seconds through the main rooms, made from the measured model. Keep this page open while it is made.</p>
      {house.video && !busy && <video src={house.video} controls playsInline preload="metadata" />}
      {busy && viewer ? (
        <>
          <Working part={part}>{sending ? "Saving the film" : "Making the film"}</Working>
          {!sending && (
            <button type="button" className="link" onClick={() => stop.current?.abort()}>
              Stop
            </button>
          )}
        </>
      ) : (
        <div className="actions">
          <button type="button" className="main" disabled={!viewer} onClick={make}>
            {house.video ? "Make it again" : "Make the film"}
          </button>
          {house.video && (
            <button type="button" onClick={save}>
              Download
            </button>
          )}
        </div>
      )}
      <Problem>{error}</Problem>
    </section>
  );
}

function Mood_Films({ house, viewer }) {
  const { data: films, load, setData } = useLoad(`/houses/${house.id}/films`);
  const { data: setup } = useLoad("/settings/setup");
  const { busy, error, run } = useTask();
  const reload = useCallback(() => load(), [load]);
  useRepeat(reload, Boolean(films?.some((film) => film.status === "waiting")), 4000);

  const make = (event) => {
    event.preventDefault();
    const move = new FormData(event.currentTarget).get("move");
    run(async () => {
      const parts = [["picture", await viewer.picture(), "view.jpg"], ["move", move]];
      const { data } = await upload(`/houses/${house.id}/films`, parts);
      setData((old) => [data, ...(old || [])]);
    });
  };

  return (
    <section>
      <h2>AI film</h2>
      <p>
        A few moody seconds from the view that you see above. The AI may change details of the room, so use it for adverts and not as a
        promise.
      </p>
      {setup && !setup.films.ready && (
        <p>
          Not set up yet. <Link to="/settings">See which models to use</Link>.
        </p>
      )}
      {setup?.films.ready && (
        <form onSubmit={make} className="row_form">
          <Field label="The camera" name="move" as="select">
            <option value="forward">Glides forward</option>
            <option value="around">Moves sideways</option>
            <option value="still">Stands still</option>
          </Field>
          <button type="submit" disabled={busy || !viewer}>
            Make AI film
          </button>
        </form>
      )}
      <Problem>{error}</Problem>
      {films?.map((film) => (
        <div key={film.id}>
          {film.status === "waiting" && <Working>{film.step || "Waiting"}</Working>}
          {film.status === "failed" && <Problem>{film.error}</Problem>}
          {film.url && <video src={film.url} controls playsInline preload="metadata" />}
        </div>
      ))}
    </section>
  );
}
