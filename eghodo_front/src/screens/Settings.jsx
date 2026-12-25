import { useState } from "react";

import Field from "../components/Field";
import { Problem } from "../components/Notice";
import { api } from "../utils/api_action";
import { useLoad, useTask } from "../utils/use_load";

const FILM_MODELS = [
  {
    name: "Wan 2.2 TI2V-5B",
    page: "https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B",
    text: "Start here. It runs on a graphics card with about 8 GB, and its licence allows paid work. It has no chat model inside that refuses, so there is nothing to abliterate.",
  },
  {
    name: "LTX-2.3 with an abliterated Gemma 3 12B",
    page: "https://docs.comfy.org/tutorials/video/ltx/ltx-2-3",
    text: "Better motion, and sound too. It reads your words with an abliterated model, which is the closest free match to Higgsfield. It needs a very large graphics card.",
  },
];

export default function Settings() {
  const { data, error, load, setData } = useLoad("/settings");
  const { data: setup } = useLoad("/settings/setup");
  const { busy, error: failed, fields, run } = useTask();
  const [saved, setSaved] = useState(false);

  if (!data) return error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Loading…</p>;

  const save = async (body) => {
    setSaved(false);
    const answer = await run(() => api("/settings", { method: "PATCH", body }));
    if (answer) {
      setData(answer.data);
      setSaved(true);
    }
  };

  function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    save({ company: form.get("company"), phone: form.get("phone"), tolerance_mm: Number(form.get("tolerance_mm")) });
  }

  const ways = [
    ["offline", "Offline", "Uses the model you downloaded in Iwenna. Nothing leaves this computer.", setup?.ai.offline],
    ["online", "Online", "Uses Claude. Faster and writes better, and costs a little for each use.", setup?.ai.online],
    ["off", "No AI", "Everything is still measured and checked. Fixes use standard steps.", null],
  ];

  return (
    <div className="settings">
      <h1>Settings</h1>
      <Problem>{failed || fields.ai}</Problem>

      <section>
        <h2>Your company</h2>
        <form onSubmit={submit} noValidate>
          <Field label="Company name" name="company" defaultValue={data.company} help="Buyers see this beside every walkthrough." error={fields.company} />
          <Field label="WhatsApp number" name="phone" type="tel" defaultValue={data.phone} help="Buyers can press a button to write to it." error={fields.phone} />
          <Field
            label="Tolerance for new scans, in mm"
            name="tolerance_mm"
            type="number"
            min="3"
            max="100"
            defaultValue={data.tolerance_mm}
            help="Anything further off than this becomes a snag."
            error={fields.tolerance_mm}
          />
          <button type="submit" className="main" disabled={busy}>
            Save
          </button>
          {saved && <span role="status"> Saved</span>}
        </form>
      </section>

      <section>
        <h2>AI</h2>
        <p>The AI writes the text for buyers, the steps to fix a snag, and sorts your site notes. It never measures.</p>
        <fieldset disabled={busy}>
          <legend className="hidden">Which AI to use</legend>
          {ways.map(([key, label, text, state]) => (
            <label key={key} className="way">
              <input type="radio" name="ai" checked={data.ai === key} onChange={() => save({ ai: key })} />
              <span>
                <strong>{label}</strong> {text}
                {state?.ready && <span className="good">Ready: {state.model}</span>}
                {state?.problem && <span className="problem">{state.problem}</span>}
              </span>
            </label>
          ))}
        </fieldset>
      </section>

      <section>
        <h2>AI films without Higgsfield</h2>
        <p>
          Eghodo makes its own accurate film for free. For a moodier film it can use ComfyUI on this computer with one of these models.
        </p>
        {setup && (setup.films.ready ? <p className="good">Ready: ComfyUI is running.</p> : <p className="problem">{setup.films.problem}</p>)}
        <ul className="models">
          {FILM_MODELS.map((model) => (
            <li key={model.name}>
              <a href={model.page} target="_blank" rel="noreferrer">
                {model.name}
              </a>
              <p>{model.text}</p>
            </li>
          ))}
        </ul>
      </section>

      {setup && (
        <section>
          <h2>Payments and email</h2>
          <p>{{ off: "Payments are off. Put the Bachs key in .env.", test: "Bachs takes test payments only.", live: "Bachs takes real payments." }[setup.payments]}</p>
          <p>{setup.mail ? "Emails are set up." : "Emails are off, so you will not be told about new people. Put the Gmail details in .env."}</p>
        </section>
      )}
    </div>
  );
}
