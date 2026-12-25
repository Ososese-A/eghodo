import { useNavigate } from "react-router-dom";

import Field from "../components/Field";
import { Problem } from "../components/Notice";
import { api, saveToken } from "../utils/api_action";
import { useTask } from "../utils/use_load";

export default function New_Password({ onDone }) {
  const goTo = useNavigate();
  const { busy, error, fields, run } = useTask();

  async function submit(event) {
    event.preventDefault();
    // The token is behind the # sign, so the browser never sends it to any server by itself.
    const body = { token: window.location.hash.slice(1), password: new FormData(event.currentTarget).get("password") };
    const answer = await run(() => api("/auth/new-password", { method: "POST", body }));
    if (!answer) return;
    saveToken(answer.data.token);
    onDone();
    goTo("/estates", { replace: true });
  }

  return (
    <main className="narrow">
      <form onSubmit={submit} noValidate>
        <h1>Choose a new password</h1>
        <Field
          label="New password"
          name="password"
          type="password"
          autoComplete="new-password"
          help="At least 10 characters."
          error={fields.password}
        />
        <Problem>{error}</Problem>
        <button type="submit" className="main" disabled={busy}>
          Save password
        </button>
      </form>
    </main>
  );
}
