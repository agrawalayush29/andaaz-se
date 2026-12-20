import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { auth, LOCAL_MODE } from "../lib/auth";

type Mode = "signin" | "signup" | "confirm" | "forgot" | "reset";

export default function Login() {
  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const nav = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/recipes";

  if (LOCAL_MODE) return <Navigate to={from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      if (mode === "signin") {
        const r = await auth.signIn(email, password);
        if (r.nextStep.signInStep === "CONFIRM_SIGN_UP") setMode("confirm");
        else nav(from, { replace: true });
      } else if (mode === "signup") {
        await auth.signUp(email, password);
        setMode("confirm");
        setMsg("We emailed you a verification code.");
      } else if (mode === "confirm") {
        await auth.confirm(email, code);
        setMode("signin");
        setMsg("Verified. Please sign in.");
      } else if (mode === "forgot") {
        await auth.forgot(email);
        setMode("reset");
        setMsg("If that account exists, a reset code was emailed.");
      } else {
        await auth.reset(email, code, password);
        setMode("signin");
        setMsg("Password changed. Please sign in.");
      }
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  const titles: Record<Mode, string> = {
    signin: "Sign in", signup: "Create account", confirm: "Verify email", forgot: "Reset password", reset: "Choose a new password",
  };
  return (
    <form className="card narrow" onSubmit={submit} aria-labelledby="auth-title">
      <h1 id="auth-title">{titles[mode]}</h1>
      <label>Email<input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      {(mode === "confirm" || mode === "reset") && (
        <label>Code<input inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} /></label>
      )}
      {(mode === "signin" || mode === "signup" || mode === "reset") && (
        <label>Password
          <input type="password" minLength={10} required autoComplete={mode === "signin" ? "current-password" : "new-password"}
            value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
      )}
      {msg && <p className="notice" role="alert">{msg}</p>}
      <button className="btn primary" disabled={busy}>{busy ? "Please wait…" : titles[mode]}</button>
      <p className="muted small">
        {mode === "signin" ? (
          <>
            New here? <button type="button" className="link" onClick={() => setMode("signup")}>Create an account</button> ·{" "}
            <button type="button" className="link" onClick={() => setMode("forgot")}>Forgot password</button>
          </>
        ) : (
          <button type="button" className="link" onClick={() => setMode("signin")}>Back to sign in</button>
        )}
      </p>
    </form>
  );
}
