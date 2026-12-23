import AppLayout from "../layouts/AppLayout";
import { CalendarDays, Users, ClipboardList, TrendingUp } from "lucide-react";
import { useEffect, useState } from "react";
import api from "../services/api";

export default function DoctorDashboard() {
  const [appointments, setAppointments] = useState([]);
  const [patients, setPatients] = useState([]);
  const [waitlistStats, setWaitlistStats] = useState({ active_entries: 0, pending_offers: 0, successful_conversions: 0, audit: [] });
  const [reportDate, setReportDate] = useState(new Date().toISOString().slice(0, 10));
  const [report, setReport] = useState(null);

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
  }, []);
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
        <h2 className="font-bold">Today's schedule</h2>
        {appointments.length === 0 ? (
          <p className="mt-3 text-sm text-slate-500">No appointments scheduled for today.</p>
        ) : (
          <div className="mt-4 space-y-3">
            {appointments.map((item) => (
              <div key={item.id} className="flex items-center justify-between rounded-lg bg-slate-50 p-3">
                <div><p className="font-semibold">{item.patient_name}</p><p className="text-sm text-slate-500">{item.reason || "General appointment"}</p></div>
                <span className="rounded-full bg-mint px-3 py-1 text-xs font-bold text-teal">{new Date(item.scheduled_start).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
              </div>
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
