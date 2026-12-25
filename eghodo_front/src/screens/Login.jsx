import { useState } from "react";

import Field from "../components/Field";
import { Problem } from "../components/Notice";
import { api, saveToken } from "../utils/api_action";
import { useTask } from "../utils/use_load";

const WAYS = {
  log_in: { title: "Log in", path: "/auth/log-in", button: "Log in" },
  sign_up: { title: "Make an account", path: "/auth/sign-up", button: "Make account" },
  forgot: { title: "Forgot your password?", path: "/auth/forgot-password", button: "Send me a link" },
};

export default function Login({ onDone }) {
  const [way, setWay] = useState("log_in");
  const [sent, setSent] = useState(false);
  const { busy, error, fields, run } = useTask();
  const { title, path, button } = WAYS[way];

  const choose = (next) => {
    setWay(next);
    setSent(false);
    run(async () => {});
  };

  async function submit(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    const answer = await run(() => api(path, { method: "POST", body }));
    if (!answer) return;
    if (way === "forgot") {
      setSent(true);
      return;
    }
    saveToken(answer.data.token);
    onDone();
  }

  return (
    <main className="login">
      <div className="login_side">
        <p className="brand">Eghodo</p>
        <p className="login_line">Sell the house before it is built. Check it after.</p>
        <svg viewBox="0 0 90 106" aria-hidden="true">
          <path d="M2 104V2h86v102H60M46 104H2M54 104V66M54 52V2M2 60h22M38 60h28M80 60h8M54 28h16M82 28h6M70 60v14M70 86v18" />
        </svg>
      </div>
      <form key={way} onSubmit={submit} noValidate>
        <h1>{title}</h1>
        {way === "sign_up" && (
          <Field label="Company" name="company" autoComplete="organization" error={fields.company} required />
        )}
        <Field label="Email" name="email" type="email" autoComplete="username" error={fields.email} required />
        {way !== "forgot" && (
          <Field
            label="Password"
            name="password"
            type="password"
            autoComplete={way === "sign_up" ? "new-password" : "current-password"}
            help={way === "sign_up" ? "At least 10 characters." : ""}
            error={fields.password}
            required
          />
        )}
        <Problem>{error}</Problem>
        {sent && <p role="status">If this email has an account, a link is on its way. It works for one hour.</p>}
        <button type="submit" className="main" disabled={busy}>
          {button}
        </button>
        <p className="login_other">
          {way !== "log_in" && (
            <button type="button" className="link" onClick={() => choose("log_in")}>
              Log in
            </button>
          )}
          {way === "log_in" && (
            <>
              <button type="button" className="link" onClick={() => choose("sign_up")}>
                Make an account
              </button>
              <button type="button" className="link" onClick={() => choose("forgot")}>
                Forgot password
              </button>
            </>
          )}
        </p>
      </form>
    </main>
  );
}
