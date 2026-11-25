import { useEffect, useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import AuthShell from "../components/AuthShell";
import { Button } from "../components/ui";
import { ErrorBanner } from "../components/forms";
import { parseApiError, type ApiErrorBody } from "../lib/errors";

// Synthetic demo accounts (data/users_plaintext.csv). Only present in the dev server:
// import.meta.env.DEV is false in `npm run build`, so this array is removed from production bundles.
const DEMO_USERS = import.meta.env.DEV
  ? [
      { role: "admin", username: "admin.office", password: "Kaveri@9669!" },
      { role: "lawyer", username: "adv.chakradhar.rai", password: "Monsoon@2364%" },
      { role: "client", username: "sachin.angadi", password: "Hampi@1977%" },
    ]
  : [];

export default function LoginPage() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState<ApiErrorBody | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { document.title = "Sign in · Legal Case Management System"; }, []);

  if (user) return <Navigate to={from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMissing(!username.trim() || !password);
    if (!username.trim() || !password) return;
    setBusy(true);
    try {
      await login(username.trim(), password);
      nav(from, { replace: true });
    } catch (err) {
      setError(parseApiError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell>
      <h2 className="page-title">Sign in</h2>
      <p className="page-subtitle">Welcome back. Use the account your firm administrator gave you, or the one you created.</p>
      <form onSubmit={submit} className="mt-8 space-y-5" noValidate>
        <label className="block">
          <span className="label">Username</span>
          <input className={`input ${missing && !username.trim() ? "input-error" : ""}`} autoComplete="username" autoFocus
            value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label className="block">
          <span className="label">Password</span>
          <input type="password" className={`input ${missing && !password ? "input-error" : ""}`} autoComplete="current-password"
            value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {missing && <p className="text-sm text-red-700" role="alert">Enter your username and password.</p>}
        <ErrorBanner error={error} />
        <Button type="submit" busy={busy} className="w-full">Sign in</Button>
        <p className="text-xs text-slate-600">Five failed attempts lock the account for 15 minutes.</p>
      </form>

      <div className="mt-8 flex items-center justify-between border-t border-slate-200 pt-6 text-sm">
        <span className="text-slate-600">New client? <Link to="/signup" className="link">Create an account</Link></span>
        <Link to="/help" className="link">Help</Link>
      </div>

      {DEMO_USERS.length > 0 && (
        <p className="mt-6 text-xs text-slate-600">
          Dev demo users:{" "}
          {DEMO_USERS.map((u, i) => (
            <span key={u.role}>
              {i > 0 && " · "}
              <button type="button" className="underline decoration-slate-300 underline-offset-2 hover:text-slate-900"
                onClick={() => { setUsername(u.username); setPassword(u.password); setError(null); setMissing(false); }}>
                {u.role}
              </button>
            </span>
          ))}
        </p>
      )}
    </AuthShell>
  );
}
