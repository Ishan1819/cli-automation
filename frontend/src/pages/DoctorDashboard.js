import AppLayout from "../layouts/AppLayout";
import { CalendarDays, Users, ClipboardList, TrendingUp, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import api from "../services/api";

function AppointmentVisitHistory({ appointment }) {
  const [isOpen, setIsOpen] = useState(false);
  const [visits, setVisits] = useState([]);
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const currentVisit = visits.find((visit) => visit.appointment_id === appointment.id);

  useEffect(() => {
    if (!isOpen) return undefined;
    let active = true;
    setLoading(true);
    setError("");
    api.get(`/patients/${appointment.patient_id}`)
      .then(({ data }) => {
        if (!active) return;
        setVisits(data.visits);
        const existingVisit = data.visits.find((visit) => visit.appointment_id === appointment.id);
        setTitle(existingVisit?.title || "");
        setNotes(existingVisit?.consultation_notes || "");
      })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.detail || "Unable to load patient visit history.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [appointment.id, appointment.patient_id, isOpen]);

  const saveVisit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    const payload = {
      patient_id: appointment.patient_id,
      appointment_id: appointment.id,
      title: title.trim(),
      consultation_notes: notes.trim(),
    };
    try {
      const { data } = currentVisit
        ? await api.put(`/visits/${currentVisit.id}`, payload)
        : await api.post("/visits/", payload);
      setVisits((existing) => [data, ...existing.filter((visit) => visit.id !== data.id)].slice(0, 10));
      setNotice("Visit details saved.");
    } catch (requestError) {
      setError(requestError.response?.data?.detail || "Unable to save visit details.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <button
        type="button"
        onClick={() => setIsOpen((open) => !open)}
        aria-expanded={isOpen}
        aria-label={`${isOpen ? "Hide" : "Show"} visit history for ${appointment.patient_name}`}
        className="flex w-full items-center justify-between rounded-lg bg-slate-50 p-3 text-left hover:bg-slate-100"
      >
        <div>
          <p className="font-semibold">{appointment.patient_name}</p>
          <p className="text-sm text-slate-500">{appointment.reason || "General appointment"}</p>
        </div>
        <div className="flex items-center gap-3">
          <span className="rounded-full bg-mint px-3 py-1 text-xs font-bold text-teal">
            {new Date(appointment.scheduled_start).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
          </span>
          <ChevronRight size={18} className={`text-slate-500 transition-transform ${isOpen ? "rotate-90" : ""}`} />
        </div>
      </button>
      {isOpen && (
        <div className="mt-3 rounded-lg border p-4">
          <h3 className="font-semibold">Last 10 visits</h3>
          {loading ? (
            <p className="mt-3 text-sm text-slate-500">Loading visit history…</p>
          ) : (
            <>
              {visits.length === 0 ? (
                <p className="mt-3 text-sm text-slate-500">No previous visit notes.</p>
              ) : (
                <div className="mt-3 space-y-3">
                  {visits.map((visit) => (
                    <article key={visit.id} className="rounded-lg bg-slate-50 p-3">
                      <p className="text-xs text-slate-500">
                        {new Date(visit.visit_datetime).toLocaleString()}
                      </p>
                      <p className="mt-1 font-semibold">{visit.title || "Visit"}</p>
                      {visit.consultation_notes && (
                        <p className="mt-1 whitespace-pre-wrap text-sm text-slate-600">{visit.consultation_notes}</p>
                      )}
                    </article>
                  ))}
                </div>
              )}
              <form onSubmit={saveVisit} className="mt-5 space-y-3 border-t pt-4">
                <h3 className="font-semibold">{currentVisit ? "Update this visit" : "Current visit"}</h3>
                <label className="block text-sm font-medium text-slate-700">
                  Visit title
                  <input
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    required
                    maxLength={200}
                    className="mt-1 w-full rounded-lg border px-3 py-2"
                    placeholder="Reason for this visit"
                  />
                </label>
                <label className="block text-sm font-medium text-slate-700">
                  Visit details
                  <textarea
                    value={notes}
                    onChange={(event) => setNotes(event.target.value)}
                    required
                    rows={4}
                    className="mt-1 w-full rounded-lg border px-3 py-2"
                    placeholder="What happened during the visit?"
                  />
                </label>
                {error && <p className="text-sm text-red-700" role="alert">{error}</p>}
                {notice && <p className="text-sm text-emerald-700" role="status">{notice}</p>}
                <button
                  type="submit"
                  disabled={saving || loading}
                  className="rounded-lg bg-teal px-4 py-2 text-sm font-semibold text-white disabled:opacity-60"
                >
                  {saving ? "Saving…" : currentVisit ? "Update visit" : "Save visit"}
                </button>
              </form>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default function DoctorDashboard() {
  const [appointments, setAppointments] = useState([]);
  const [patients, setPatients] = useState([]);
  const [waitlistStats, setWaitlistStats] = useState({ active_entries: 0, pending_offers: 0, successful_conversions: 0, audit: [] });
  const [reportDate, setReportDate] = useState(new Date().toISOString().slice(0, 10));
  const [report, setReport] = useState(null);
  const [calendarStatus, setCalendarStatus] = useState(null);
  const [clinicLocation, setClinicLocation] = useState("");
  const [calendarBusy, setCalendarBusy] = useState(false);
  const [locationBusy, setLocationBusy] = useState(false);
  const [calendarError, setCalendarError] = useState("");
  const [calendarNotice, setCalendarNotice] = useState("");

  const loadReport = (date) => {
    api.get("/reports/daily", { params: { report_date: date, include_observations: true } })
      .then(({ data }) => setReport(data))
      .catch(() => setReport(null));
  };

  useEffect(() => {
    api.get("/appointments/?scope=today").then(({ data }) => setAppointments(data)).catch(() => {});
    api.get("/patients/").then(({ data }) => setPatients(data)).catch(() => {});
    api.get("/waitlist/stats").then(({ data }) => setWaitlistStats(data)).catch(() => {});
    loadReport(reportDate);
    api.get("/auth/google/status")
      .then(({ data }) => {
        setCalendarStatus(data);
        setClinicLocation(data.clinic_location || "");
      })
      .catch((error) => {
        setCalendarError(error.response?.data?.detail || "Unable to load Google Calendar connection status.");
      });

    const result = new URLSearchParams(window.location.search).get("google_calendar");
    if (result === "connected") setCalendarNotice("Google Calendar connected.");
    if (result === "denied") setCalendarError("Google Calendar connection was cancelled.");
    if (result === "error") setCalendarError("Google Calendar could not be connected. Check the backend logs and try again.");
    if (result) window.history.replaceState({}, "", window.location.pathname);
  }, []);

  const connectGoogleCalendar = async () => {
    setCalendarBusy(true);
    setCalendarError("");
    setCalendarNotice("");
    try {
      const { data } = await api.get("/auth/google/connect");
      window.location.assign(data.authorization_url);
    } catch (error) {
      setCalendarError(error.response?.data?.detail || "Unable to start Google Calendar authorization.");
      setCalendarBusy(false);
    }
  };

  const disconnectGoogleCalendar = async () => {
    setCalendarBusy(true);
    setCalendarError("");
    setCalendarNotice("");
    try {
      const { data } = await api.post("/auth/google/disconnect");
      setCalendarNotice(
        data.provider_revocation === "revoked"
          ? "Google Calendar disconnected."
          : "Disconnected locally. Google did not confirm remote token revocation.",
      );
      const { data: status } = await api.get("/auth/google/status");
      setCalendarStatus(status);
    } catch (error) {
      setCalendarError(error.response?.data?.detail || "Unable to disconnect Google Calendar.");
    } finally {
      setCalendarBusy(false);
    }
  };

  const saveClinicLocation = async (event) => {
    event.preventDefault();
    setLocationBusy(true);
    setCalendarError("");
    setCalendarNotice("");
    try {
      await api.put("/auth/google/location", { location: clinicLocation });
      setCalendarNotice("Clinic location saved. Pending calendar events will retry automatically.");
      const { data } = await api.get("/auth/google/status");
      setCalendarStatus(data);
      setClinicLocation(data.clinic_location || "");
    } catch (error) {
      setCalendarError(error.response?.data?.detail || "Unable to save the clinic location.");
    } finally {
      setLocationBusy(false);
    }
  };
  const cards = [
    ["Today's appointments", String(appointments.length), CalendarDays],
    ["Active patients", String(patients.length), Users],
    ["Waitlist entries", String(waitlistStats.active_entries), ClipboardList],
    ["New registrations", String(report?.new_patient_registrations ?? 0), TrendingUp],
  ];
  return (
    <AppLayout title="Doctor dashboard" subtitle="Your clinic overview">
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map(([label, value, Icon]) => (
          <div key={label} className="rounded-xl border bg-white p-5 shadow-sm">
            <Icon className="text-teal" size={22} />
            <p className="mt-4 text-3xl font-bold">{value}</p>
            <p className="mt-1 text-sm text-slate-500">{label}</p>
          </div>
        ))}
      </section>
      <section className="mt-6 rounded-xl border bg-white p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-bold uppercase tracking-widest text-teal">Clinic integrations</p>
            <h2 className="mt-1 font-bold">Google Calendar</h2>
            <p className="mt-1 text-sm text-slate-500">
              {calendarStatus?.connected
                ? `Connected as ${calendarStatus.account_email}`
                : calendarStatus?.status === "reauth_required"
                  ? "Google authorization needs to be reconnected."
                  : "Connect one Google account for clinic appointment invitations."}
            </p>
            {calendarStatus?.pending_sync_count > 0 && (
              <p className="mt-1 text-sm text-amber-700">
                {calendarStatus.pending_sync_count} appointment calendar update(s) are waiting to sync.
              </p>
            )}
            {calendarStatus?.failed_sync_count > 0 && (
              <p className="mt-1 text-sm text-red-700">
                {calendarStatus.failed_sync_count} appointment calendar update(s) need attention. Check the clinic location or reconnect Google Calendar.
              </p>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={connectGoogleCalendar}
              disabled={calendarBusy}
              className="rounded-lg bg-teal px-4 py-2 text-sm font-semibold text-white disabled:opacity-60"
            >
              {calendarBusy ? "Working…" : calendarStatus?.connected ? "Reconnect Google Calendar" : "Connect Google Calendar"}
            </button>
            {calendarStatus?.connected && (
              <button
                type="button"
                onClick={disconnectGoogleCalendar}
                disabled={calendarBusy}
                className="rounded-lg border px-4 py-2 text-sm font-semibold text-slate-700 disabled:opacity-60"
              >
                Disconnect
              </button>
            )}
          </div>
        </div>
        <form onSubmit={saveClinicLocation} className="mt-5 flex flex-wrap items-end gap-3">
          <label className="min-w-64 flex-1 text-sm font-medium text-slate-700">
            Clinic location for invitations
            <input
              value={clinicLocation}
              onChange={(event) => setClinicLocation(event.target.value)}
              maxLength={500}
              placeholder="Clinic street address"
              className="mt-1 w-full rounded-lg border px-3 py-2"
            />
          </label>
          <button
            type="submit"
            disabled={locationBusy}
            className="rounded-lg border px-4 py-2 text-sm font-semibold text-slate-700 disabled:opacity-60"
          >
            {locationBusy ? "Saving…" : "Save location"}
          </button>
        </form>
        {calendarError && <p className="mt-3 text-sm text-red-700" role="alert">{calendarError}</p>}
        {calendarNotice && <p className="mt-3 text-sm text-emerald-700" role="status">{calendarNotice}</p>}
      </section>
      <section className="mt-6 rounded-xl border bg-white p-6">
        <h2 className="font-bold">Today's schedule</h2>
        {appointments.length === 0 ? (
          <p className="mt-3 text-sm text-slate-500">No appointments scheduled for today.</p>
        ) : (
          <div className="mt-4 space-y-3">
            {appointments.map((item) => (
              <AppointmentVisitHistory key={item.id} appointment={item} />
            ))}
          </div>
        )}
      </section>
      <section className="mt-6 rounded-xl border bg-white p-6">
        <h2 className="font-bold">Patient directory</h2>
        {patients.length === 0 ? (
          <p className="mt-3 text-sm text-slate-500">No registered patients yet.</p>
        ) : (
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {patients.map((patient) => (
              <div key={patient.id} className="rounded-lg border p-4"><p className="font-semibold">{patient.full_name}</p><p className="text-sm text-slate-500">{patient.email}</p></div>
            ))}
          </div>
        )}
      </section>
      <section className="mt-6 grid gap-4 sm:grid-cols-3">
        <div className="rounded-xl border bg-white p-5"><p className="text-3xl font-bold">{waitlistStats.pending_offers}</p><p className="mt-1 text-sm text-slate-500">Pending offers</p></div>
        <div className="rounded-xl border bg-white p-5"><p className="text-3xl font-bold">{waitlistStats.successful_conversions}</p><p className="mt-1 text-sm text-slate-500">Successful conversions</p></div>
        <div className="rounded-xl border bg-white p-5"><p className="text-sm font-bold">Recent waitlist activity</p><div className="mt-2 space-y-1">{waitlistStats.audit.slice(0, 4).map((item, index) => <p key={index} className="text-xs text-slate-500">{item.action}</p>)}</div></div>
      </section>
      <section className="mt-6 rounded-xl border bg-white p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-bold uppercase tracking-widest text-teal">Reports</p>
            <h2 className="mt-1 font-bold">Daily clinic report</h2>
          </div>
          <input
            type="date"
            value={reportDate}
            onChange={(event) => {
              setReportDate(event.target.value);
              loadReport(event.target.value);
            }}
            className="rounded-lg border px-3 py-2 text-sm"
          />
        </div>
        {report ? (
          <>
            <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {[
                ["Total appointments", report.total_appointments],
                ["Completed", report.completed_appointments],
                ["Cancelled", report.cancelled_appointments],
                ["Missed / no-shows", report.missed_appointments],
                ["Upcoming", report.upcoming_appointments],
                ["Waitlist offers", report.waitlist_offers_sent],
                ["Conversions", report.successful_waitlist_conversions],
                ["Available slots", report.available_slots],
              ].map(([label, value]) => (
                <div key={label} className="rounded-lg bg-slate-50 p-4">
                  <p className="text-2xl font-bold">{value}</p>
                  <p className="mt-1 text-xs text-slate-500">{label}</p>
                </div>
              ))}
            </div>
            {report.observations && (
              <div className="mt-5 rounded-lg bg-mint p-4">
                <p className="text-xs font-bold uppercase tracking-widest text-teal">Clinic observations</p>
                <p className="mt-2 text-sm text-slate-700">{report.observations}</p>
              </div>
            )}
          </>
        ) : (
          <p className="mt-4 text-sm text-slate-500">Select a date to load clinic metrics.</p>
        )}
      </section>
    </AppLayout>
  );
}
