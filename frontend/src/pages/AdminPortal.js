import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import AppLayout from "../layouts/AppLayout";
import { useAuth } from "../context/AuthContext";
import api from "../services/api";

function AppointmentAdminCard({ appointment, onNoShow, onRebook, busy }) {
  const [scheduledStart, setScheduledStart] = useState("");
  const [patientConfirmed, setPatientConfirmed] = useState(false);
  const noShowEligible = new Date(appointment.no_show_eligible_at) <= new Date();
  return (
    <article className="rounded-xl border bg-white p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">{appointment.patient_name || "Patient"}</h3>
          <p className="mt-1 text-sm text-slate-500">
            {appointment.doctor_name} · {new Date(appointment.scheduled_start).toLocaleString()}
          </p>
        </div>
        <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold">{appointment.status}</span>
      </div>
      {appointment.status === "no_show" ? (
        <form
          className="mt-4 space-y-3 border-t pt-4"
          onSubmit={(event) => {
            event.preventDefault();
            onRebook(appointment.id, scheduledStart, patientConfirmed);
          }}
        >
          <h4 className="font-semibold">Rebook after patient confirmation</h4>
          <label className="block text-sm font-medium text-slate-700">
            Available appointment time ({appointment.duration_minutes} minutes)
            <input
              type="datetime-local"
              value={scheduledStart}
              onChange={(event) => setScheduledStart(event.target.value)}
              required
              className="mt-1 w-full rounded-lg border px-3 py-2"
            />
          </label>
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={patientConfirmed}
              onChange={(event) => setPatientConfirmed(event.target.checked)}
              required
              className="mt-1"
            />
            The patient confirmed this new appointment.
          </label>
          <button type="submit" disabled={busy} className="rounded-lg bg-teal px-4 py-2 text-sm font-semibold text-white disabled:opacity-60">
            {busy ? "Booking…" : "Book new appointment"}
          </button>
        </form>
      ) : ["scheduled", "confirmed"].includes(appointment.status) ? (
        <div className="mt-4 border-t pt-4">
          <p className="text-sm text-slate-500">
            No-show confirmation available {new Date(appointment.no_show_eligible_at).toLocaleString()}.
          </p>
          <button
            type="button"
            onClick={() => onNoShow(appointment.id)}
            disabled={busy || !noShowEligible}
            className="mt-3 rounded-lg border border-red-200 px-4 py-2 text-sm font-semibold text-red-700 disabled:opacity-50"
          >
            {busy ? "Updating…" : "Confirm no-show"}
          </button>
        </div>
      ) : appointment.cancellation_reason ? (
        <p className="mt-3 text-sm text-slate-500">Cancellation reason: {appointment.cancellation_reason}</p>
      ) : null}
    </article>
  );
}

export default function AdminPortal() {
  const { user, loginAdmin, registerAdmin } = useAuth();
  const [mode, setMode] = useState("login");
  const [form, setForm] = useState({ full_name: "", email: "", password: "" });
  const [appointments, setAppointments] = useState([]);
  const [busyAppointmentId, setBusyAppointmentId] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadAppointments = async () => {
    const { data } = await api.get("/appointments/?scope=today");
    setAppointments(data);
  };

  useEffect(() => {
    if (user?.role !== "admin") return undefined;
    let active = true;
    api.get("/appointments/?scope=today")
      .then(({ data }) => {
        if (active) setAppointments(data);
      })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.detail || "Unable to load today's appointments.");
      });
    return () => {
      active = false;
    };
  }, [user?.id, user?.role]);

  if (user && user.role !== "admin") {
    return <main className="mx-auto max-w-xl p-8 text-center">This page is for clinic administrators.</main>;
  }

  const submitAuth = async (event) => {
    event.preventDefault();
    setError("");
    try {
      if (mode === "register") {
        await registerAdmin(form);
      } else {
        await loginAdmin(form.email, form.password);
      }
    } catch (requestError) {
      setError(requestError.response?.data?.detail || "Unable to sign in.");
    }
  };

  const confirmNoShow = async (appointmentId) => {
    setBusyAppointmentId(appointmentId);
    setError("");
    setNotice("");
    try {
      await api.post(`/appointments/${appointmentId}/no-show`);
      await loadAppointments();
      setNotice("No-show confirmed and recorded.");
    } catch (requestError) {
      setError(requestError.response?.data?.detail || "Unable to confirm no-show.");
    } finally {
      setBusyAppointmentId(null);
    }
  };

  const rebookAppointment = async (appointmentId, scheduledStart, patientConfirmed) => {
    setBusyAppointmentId(appointmentId);
    setError("");
    setNotice("");
    try {
      await api.post(`/appointments/${appointmentId}/late-rebook`, {
        scheduled_start: scheduledStart,
        patient_confirmed: patientConfirmed,
      });
      await loadAppointments();
      setNotice("The confirmed new appointment was booked and the original no-show was retained.");
    } catch (requestError) {
      setError(requestError.response?.data?.detail || "Unable to book the new appointment.");
    } finally {
      setBusyAppointmentId(null);
    }
  };

  if (user?.role === "admin") {
    return (
      <AppLayout title="Clinic administration" subtitle="Review today's appointments and manage confirmed no-shows">
        {error && <p className="mb-4 text-sm text-red-700" role="alert">{error}</p>}
        {notice && <p className="mb-4 text-sm text-emerald-700" role="status">{notice}</p>}
        {appointments.length === 0 ? (
          <p className="rounded-xl border bg-white p-5 text-sm text-slate-500">No appointments scheduled for today.</p>
        ) : (
          <div className="space-y-3">
            {appointments.map((appointment) => (
              <AppointmentAdminCard
                key={appointment.id}
                appointment={appointment}
                onNoShow={confirmNoShow}
                onRebook={rebookAppointment}
                busy={busyAppointmentId === appointment.id}
              />
            ))}
          </div>
        )}
      </AppLayout>
    );
  }

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-12">
      <section className="mx-auto max-w-md rounded-xl border bg-white p-6 shadow-sm">
        <Link to="/doctor" className="text-sm font-semibold text-teal">Clinic staff sign-in</Link>
        <p className="mt-6 text-xs font-bold uppercase tracking-widest text-teal">Administrator access</p>
        <h1 className="mt-2 text-2xl font-bold">{mode === "login" ? "Sign in" : "Register approved admin"}</h1>
        <p className="mt-2 text-sm text-slate-500">
          Registration is restricted to email addresses configured in the backend ADMIN_EMAILS allowlist.
        </p>
        <form onSubmit={submitAuth} className="mt-5 space-y-4">
          {mode === "register" && (
            <label className="block text-sm font-medium">
              Name
              <input
                value={form.full_name}
                onChange={(event) => setForm({ ...form, full_name: event.target.value })}
                required
                minLength={2}
                maxLength={200}
                autoComplete="name"
                className="mt-1 w-full rounded-lg border px-3 py-2"
              />
            </label>
          )}
          <label className="block text-sm font-medium">
            Email
            <input
              type="email"
              value={form.email}
              onChange={(event) => setForm({ ...form, email: event.target.value })}
              required
              autoComplete="email"
              className="mt-1 w-full rounded-lg border px-3 py-2"
            />
          </label>
          <label className="block text-sm font-medium">
            Password
            <input
              type="password"
              value={form.password}
              onChange={(event) => setForm({ ...form, password: event.target.value })}
              required
              minLength={mode === "register" ? 12 : 1}
              maxLength={128}
              autoComplete={mode === "register" ? "new-password" : "current-password"}
              className="mt-1 w-full rounded-lg border px-3 py-2"
            />
          </label>
          {error && <p className="text-sm text-red-700" role="alert">{error}</p>}
          <button type="submit" className="w-full rounded-lg bg-teal px-4 py-2 font-semibold text-white">
            {mode === "login" ? "Sign in as administrator" : "Create administrator account"}
          </button>
        </form>
        <button
          type="button"
          onClick={() => {
            setMode((current) => current === "login" ? "register" : "login");
            setError("");
          }}
          className="mt-4 text-sm font-semibold text-teal"
        >
          {mode === "login" ? "Register an approved administrator" : "Back to administrator sign-in"}
        </button>
      </section>
    </main>
  );
}
