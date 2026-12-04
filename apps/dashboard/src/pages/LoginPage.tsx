import { type FormEvent, useState } from "react";
import { api } from "../api/endpoints";
import type { SessionOut } from "../api/types.gen";
import { Notice, Problem } from "../components/ui";

export function LoginPage({
  notice,
  onSignedIn,
}: {
  notice: string | null;
  onSignedIn: (session: SessionOut) => void;
}) {
  const [token, setToken] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const session = await api.login(token.trim());
      setToken("");
      onSignedIn(session);
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form className="card login-card" onSubmit={submit}>
        <h1>AI Content Command Centre</h1>
        <p>
          Sign in with your operator token: the value of <code>ACCC_OPERATOR_TOKEN</code> in the{" "}
          <code>.env</code> file on this computer.
        </p>
        {notice ? <Notice tone="warning">{notice}</Notice> : null}
        <label htmlFor="token">Operator token</label>
        <input
          id="token"
          type="password"
          autoComplete="current-password"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          required
          autoFocus
        />
        <Problem error={error} />
        <button type="submit" className="primary" disabled={busy || !token.trim()}>
          {busy ? "Signing in..." : "Sign in"}
        </button>
        <p className="muted small">
          The token is exchanged for a session cookie that page scripts cannot read. It is not
          saved in the browser.
        </p>
      </form>
    </main>
  );
}
