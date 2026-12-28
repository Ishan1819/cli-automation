import { useState } from "react";
import { ArrowLeft, ArrowRight, HeartPulse, ShieldCheck } from "lucide-react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

export default function AuthPage() {
  const { user, login, logout, register } = useAuth();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const mode = searchParams.get("mode") === "register" ? "register" : "login";
  const [form, setForm] = useState({ email: "", password: "", full_name: "", specialty: "" });
  const [error, setError] = useState("");

  if (user?.role === "doctor") return <Navigate to="/doctor" replace />;
  if (user?.role === "admin") return <Navigate to="/admin" replace />;

  const submit = async (event) => {
    event.preventDefault();
    setError("");
    try {
      let session;
      if (mode === "login") {
        session = await login(form.email, form.password);
      } else {
        session = await register({
          full_name: form.full_name,
          specialty: form.specialty,
          email: form.email,
          password: form.password,
        });
      }
      if (session.role !== "doctor") {
        await logout();
        setError("This sign-in page is for clinician accounts.");
        return;
      }
      navigate("/doctor");
    } catch (err) {
      setError(err.response?.data?.detail || "Unable to continue");
    }
  };

  const set = (key) => (event) => setForm({ ...form, [key]: event.target.value });
  const setMode = (nextMode) => setSearchParams(nextMode === "register" ? { mode: nextMode } : {});

  return (
    <main className="auth-page">
      <section className="auth-story">
        <Link className="auth-brand" to="/">
          <span className="brand-mark"><HeartPulse size={20} strokeWidth={2.2} /></span>
          Aetheris
        </Link>
        <div className="auth-story-copy">
          <span className="auth-story-kicker"><ShieldCheck size={15} /> Clinician workspace</span>
          <h1>Care feels better when everything is <em>in sync.</em></h1>
          <p>A focused space for clinicians to manage schedules and coordinate patient care.</p>
        </div>
        <div className="auth-story-foot"><span>01</span> Aetheris clinician portal</div>
      </section>
      <section className="auth-panel">
        <Link className="auth-back" to="/"><ArrowLeft size={16} /> Back to home</Link>
        <form onSubmit={submit} className="auth-form">
          <p className="auth-kicker">CLINICIAN ACCESS</p>
          <h2>{mode === "login" ? "Welcome back." : "Create your account."}</h2>
          <p className="auth-intro">{mode === "login" ? "Sign in to your clinician workspace." : "Register with your name, email, and password."}</p>

          {error && <p className="auth-error" role="alert">{error}</p>}
          {mode === "register" && (
            <>
              <label className="auth-label">Your name<input className="auth-input" value={form.full_name} onChange={set("full_name")} required autoComplete="name" /></label>
              <label className="auth-label">Specialty<input className="auth-input" value={form.specialty} onChange={set("specialty")} required autoComplete="organization-title" /></label>
            </>
          )}
          <label className="auth-label">Email address<input type="email" className="auth-input" value={form.email} onChange={set("email")} required autoComplete="email" /></label>
          <label className="auth-label">Password<input type="password" className="auth-input" value={form.password} onChange={set("password")} required autoComplete={mode === "login" ? "current-password" : "new-password"} /></label>
          <button className="auth-submit">{mode === "login" ? "Sign in" : "Create clinician account"}<ArrowRight size={16} /></button>
          <p className="auth-switch-prompt">
            {mode === "login" ? "New clinician?" : "Already have an account?"}
            <button type="button" onClick={() => setMode(mode === "login" ? "register" : "login")}>
              {mode === "login" ? "Create an account" : "Sign in"}
            </button>
          </p>
          <p className="auth-privacy"><ShieldCheck size={14} /> This portal is for clinicians.</p>
          <p className="auth-switch-prompt"><Link to="/admin">Administrator access</Link></p>
        </form>
        <p className="auth-footer">© 2026 Aetheris Health</p>
      </section>
    </main>
  );
}
