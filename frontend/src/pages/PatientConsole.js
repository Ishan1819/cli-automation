import AppLayout from "../layouts/AppLayout";
import { useEffect, useState } from "react";
import api from "../services/api";
import { useAuth } from "../context/AuthContext";

export function PatientOtpAccess({ onBack }) {
  const { requestPatientOtp, verifyPatientOtp } = useAuth();
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [code, setCode] = useState("");
  const [codeSent, setCodeSent] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const requestCode = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const result = await requestPatientOtp({
        email,
        full_name: fullName.trim() || undefined,
      });
      setCodeSent(true);
      setNotice(result.message);
    } catch (requestError) {
      setError(requestError.response?.data?.detail || "Unable to send a verification code.");
    } finally {
      setLoading(false);
    }
  };

  const verifyCode = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await verifyPatientOtp({ email, code });
    } catch (verificationError) {
      setError(verificationError.response?.data?.detail || "Unable to verify this code.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="patient-otp-page">
      <section className="patient-otp-card">
        <button type="button" onClick={onBack} className="patient-otp-back">← Back to home</button>
        <p className="patient-otp-kicker">Secure patient access</p>
        <h1>Your care, all in one place.</h1>
        <p className="patient-otp-intro">
          Get a one-time code by email to access appointments, visit history, reminders, and clinic assistance. No password needed.
        </p>
        <form onSubmit={codeSent ? verifyCode : requestCode} className="mt-6 space-y-4">
          <label className="patient-otp-label">
            Email address
            <input
              type="email"
              className="patient-otp-input"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
              required
              disabled={codeSent}
            />
          </label>
          {!codeSent && (
            <>
              <p className="patient-otp-notice">Returning patients only need their email. New patients: add your name below.</p>
              <details className="patient-otp-details">
                <summary>First time here? Add your name</summary>
                <p>We’ll connect your new patient account to this clinic automatically.</p>
                <label className="patient-otp-label">
                  Your name
                  <input
                    className="patient-otp-input"
                    value={fullName}
                    onChange={(event) => setFullName(event.target.value)}
                    autoComplete="name"
                  />
                </label>
              </details>
            </>
          )}
          {codeSent && (
            <label className="patient-otp-label">
              Six-digit email code
              <input
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9]{6}"
                maxLength={6}
                className="patient-otp-input patient-otp-code"
                value={code}
                onChange={(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
                required
              />
            </label>
          )}
          {error && <p className="patient-otp-error" role="alert">{error}</p>}
          <button
            className="patient-otp-submit"
            disabled={loading}
          >
            {loading ? "Please wait..." : codeSent ? "Verify and continue" : "Email me a code"}
          </button>
          {codeSent && (
            <div className="space-y-3">
              {notice && <p className="patient-otp-notice" role="status">{notice}</p>}
              <p className="patient-otp-notice">Only the most recent code works, and it expires after 5 minutes. If this is your first visit and you didn’t add your name, go back and add it before requesting a new code. Check Spam and Promotions if you don’t see the message.</p>
              <button type="button" onClick={() => { setCodeSent(false); setCode(""); setError(""); setNotice(""); }} className="patient-otp-link">
                Change email or add your name
              </button>
            </div>
          )}
        </form>
      </section>
    </main>
  );
}

export default function PatientConsole() {
  const { user } = useAuth();
  const [appointments, setAppointments] = useState([]);
  const [visits, setVisits] = useState([]);
  const [doctors, setDoctors] = useState([]);
  const [doctorId, setDoctorId] = useState("");
  const [scheduledStart, setScheduledStart] = useState("");
  const [reason, setReason] = useState("");
  const [chatMessages, setChatMessages] = useState([]);
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [waitlistOffers, setWaitlistOffers] = useState([]);
  const [waitlistDoctorId, setWaitlistDoctorId] = useState("");
  const [waitlistDuration, setWaitlistDuration] = useState("30");
  const [reminders, setReminders] = useState([]);

  const refresh = () => {
    api.get("/appointments/").then(({ data }) => setAppointments(data)).catch(() => {});
    api.get("/visits/my").then(({ data }) => setVisits(data)).catch(() => {});
  };
  useEffect(() => {
    if (user?.role !== "patient") return;
    refresh();
    api.get("/doctors/").then(({ data }) => { setDoctors(data); setDoctorId(data[0]?.id || ""); }).catch(() => {});
    api.get("/chat/history").then(({ data }) => setChatMessages(data)).catch(() => {});
    api.get("/waitlist/offers").then(({ data }) => setWaitlistOffers(data)).catch(() => {});
    api.get("/reminders/my").then(({ data }) => setReminders(data)).catch(() => {});
  }, [user?.id, user?.role]);

  const joinWaitlist = async (event) => {
    event.preventDefault();
    await api.post("/waitlist/join", {
      doctor_id: waitlistDoctorId ? Number(waitlistDoctorId) : null,
      duration_minutes: Number(waitlistDuration),
    });
  };

  const respondToOffer = async (offerId, action) => {
    await api.post(`/waitlist/offers/${offerId}/${action}`);
    const { data } = await api.get("/waitlist/offers");
    setWaitlistOffers(data);
    refresh();
  };

  const sendChat = async (event) => {
    event.preventDefault();
    if (!chatInput.trim()) return;
    const message = chatInput.trim();
    setChatMessages((items) => [...items, { role: "patient", content: message }]);
    setChatInput("");
    setChatLoading(true);
    try {
      const { data } = await api.post("/chat/", { message });
      setChatMessages((items) => [...items, { role: "assistant", content: data.reply, agent_type: data.agent_type }]);
    } catch (error) {
      setChatMessages((items) => [...items, { role: "assistant", content: "The clinic assistant is unavailable right now." }]);
    } finally {
      setChatLoading(false);
    }
  };

  const book = async (event) => {
    event.preventDefault();
    await api.post("/appointments/", { patient_id: 0, doctor_id: Number(doctorId), scheduled_start: scheduledStart, duration_minutes: 30, reason });
    setScheduledStart("");
    setReason("");
    refresh();
  };

  const cancel = async (id) => {
    await api.post(`/appointments/${id}/cancel`);
    refresh();
  };

  return (
    <AppLayout title="Patient console" subtitle="Appointments and clinic assistance">
      <section className="grid gap-6 lg:grid-cols-2">
        <form onSubmit={book} className="rounded-xl border bg-white p-6">
          <h2 className="font-bold">Book an appointment</h2>
          <label className="mt-4 block text-sm font-medium">Doctor<select className="mt-1 w-full rounded-lg border px-3 py-2" value={doctorId} onChange={(event) => setDoctorId(event.target.value)}>{doctors.map((doctor) => <option key={doctor.id} value={doctor.id}>{doctor.full_name}</option>)}</select></label>
          <label className="mt-4 block text-sm font-medium">Date and time<input type="datetime-local" className="mt-1 w-full rounded-lg border px-3 py-2" value={scheduledStart} onChange={(event) => setScheduledStart(event.target.value)} required /></label>
          <label className="mt-4 block text-sm font-medium">Reason<input className="mt-1 w-full rounded-lg border px-3 py-2" value={reason} onChange={(event) => setReason(event.target.value)} /></label>
          <button className="mt-5 rounded-lg bg-navy px-4 py-2 text-sm font-semibold text-white" disabled={!doctorId}>Confirm booking</button>
        </form>
        <section className="rounded-xl border bg-white p-6">
          <h2 className="font-bold">My appointments</h2>
          {appointments.length === 0 ? <p className="mt-3 text-sm text-slate-500">No appointments yet.</p> : (
            <div className="mt-4 space-y-3">{appointments.map((item) => (
              <div key={item.id} className="flex justify-between rounded-lg bg-slate-50 p-3">
                <div><p className="font-semibold">{item.doctor_name}</p><p className="text-sm text-slate-500">{new Date(item.scheduled_start).toLocaleString()}</p><p className="text-xs capitalize text-teal">{item.status}</p></div>
                {item.status === "scheduled" && <button onClick={() => cancel(item.id)} className="text-sm text-red-600">Cancel</button>}
              </div>
            ))}</div>
          )}
        </section>
      </section>
      <section className="mt-6 rounded-xl border bg-white p-6">
        <h2 className="font-bold">Visit history</h2>
        {visits.length === 0 ? <p className="mt-3 text-sm text-slate-500">No visit records available.</p> : (
          <div className="mt-4 space-y-3">{visits.map((visit) => <div key={visit.id} className="rounded-lg border p-4"><p className="text-sm font-semibold">{new Date(visit.visit_datetime).toLocaleDateString()}</p><p className="mt-1 text-sm text-slate-600">{visit.follow_up_instructions || visit.diagnoses || "Clinical visit record"}</p></div>)}</div>
        )}
      </section>
      <section className="mt-6 rounded-xl border bg-white p-6">
        <h2 className="font-bold">AI clinic assistant</h2>
        <p className="mt-1 text-xs text-slate-500">General guidance only. The assistant does not diagnose or prescribe.</p>
        <div className="mt-4 max-h-72 space-y-3 overflow-y-auto rounded-lg bg-slate-50 p-4">
          {chatMessages.length === 0 ? <p className="text-sm text-slate-500">Ask about appointments, clinic reception or visit information.</p> :
            chatMessages.map((message, index) => (
              <div key={index} className={`max-w-[85%] rounded-lg p-3 text-sm ${message.role === "patient" ? "ml-auto bg-navy text-white" : "mr-auto bg-white border"}`}>{message.content}</div>
            ))}
          {chatLoading && <p className="text-sm text-slate-500">Assistant is responding...</p>}
        </div>
        <form onSubmit={sendChat} className="mt-3 flex gap-2">
          <input className="flex-1 rounded-lg border px-3 py-2" value={chatInput} onChange={(event) => setChatInput(event.target.value)} placeholder="Ask about appointments..." />
          <button className="rounded-lg bg-teal px-4 py-2 text-sm font-semibold text-white" disabled={chatLoading}>Send</button>
        </form>
      </section>
      <section className="mt-6 grid gap-6 lg:grid-cols-2">
        <form onSubmit={joinWaitlist} className="rounded-xl border bg-white p-6">
          <h2 className="font-bold">Smart waitlist</h2>
          <label className="mt-4 block text-sm font-medium">Preferred doctor<select className="mt-1 w-full rounded-lg border px-3 py-2" value={waitlistDoctorId} onChange={(event) => setWaitlistDoctorId(event.target.value)}><option value="">Any available doctor</option>{doctors.map((doctor) => <option key={doctor.id} value={doctor.id}>{doctor.full_name}</option>)}</select></label>
          <label className="mt-4 block text-sm font-medium">Visit duration<select className="mt-1 w-full rounded-lg border px-3 py-2" value={waitlistDuration} onChange={(event) => setWaitlistDuration(event.target.value)}><option value="30">30 minutes</option><option value="45">45 minutes</option><option value="60">60 minutes</option></select></label>
          <button className="mt-5 rounded-lg bg-navy px-4 py-2 text-sm font-semibold text-white">Join waitlist</button>
        </form>
        <section className="rounded-xl border bg-white p-6">
          <h2 className="font-bold">Waitlist offers</h2>
          {waitlistOffers.filter((offer) => offer.status === "pending").length === 0 ? <p className="mt-3 text-sm text-slate-500">No active offers.</p> :
            <div className="mt-4 space-y-3">{waitlistOffers.filter((offer) => offer.status === "pending").map((offer) => (
              <div key={offer.id} className="rounded-lg bg-mint p-4">
                <p className="font-semibold">{new Date(offer.slot_start).toLocaleString()}</p>
                <p className="mt-1 text-xs text-slate-500">Expires {new Date(offer.expires_at).toLocaleTimeString()}</p>
                <div className="mt-3 flex gap-3"><button onClick={() => respondToOffer(offer.id, "accept")} className="rounded bg-teal px-3 py-1 text-sm font-semibold text-white">Accept</button><button onClick={() => respondToOffer(offer.id, "decline")} className="text-sm text-red-600">Decline</button></div>
              </div>
            ))}</div>
          }
        </section>
        <section className="mt-6 rounded-xl border bg-white p-6">
          <h2 className="font-bold">Reminder status</h2>
          {reminders.length === 0 ? <p className="mt-3 text-sm text-slate-500">No reminders scheduled.</p> :
            <div className="mt-4 space-y-2">{reminders.slice(0, 8).map((reminder) => (
              <div key={reminder.id} className="flex items-center justify-between rounded-lg bg-slate-50 p-3">
                <div><p className="text-sm font-semibold capitalize">{reminder.reminder_type.replaceAll("_", " ")}</p><p className="text-xs text-slate-500">{new Date(reminder.scheduled_for).toLocaleString()}</p></div>
                <span className="rounded-full bg-mint px-3 py-1 text-xs font-bold text-teal">{reminder.status}</span>
              </div>
            ))}</div>
          }
        </section>
      </section>
    </AppLayout>
  );
}
