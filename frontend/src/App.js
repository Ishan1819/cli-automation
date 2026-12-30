import { useCallback, useEffect, useState } from "react";
import {
  Bell,
  CalendarDays,
  Check,
  ClipboardList,
  HeartPulse,
  Home,
  LoaderCircle,
  LogOut,
  Pill,
  Stethoscope,
  Users,
} from "lucide-react";
import axios from "axios";

const API_BASE = process.env.REACT_APP_API_URL || "http://127.0.0.1:8000";

const ROLES = [
  {
    key: "patient",
    label: "Patient",
    nav: [
      ["overview", "Overview"],
      ["book", "Book appointment"],
      ["track", "My appointments"],
      ["queue", "Queue"],
      ["history", "Medical history"],
      ["rx", "Prescriptions"],
      ["bill", "Billing"],
      ["notif", "Notifications"],
      ["profile", "Profile"],
    ],
  },
  {
    key: "doctor",
    label: "Doctor",
    nav: [
      ["dashboard", "Dashboard"],
      ["today", "Appointments"],
      ["queue", "Patient queue"],
      ["patients", "Patient history"],
      ["consult", "Consultation"],
      ["notif", "Notifications"],
      ["profile", "Profile"],
    ],
  },
  {
    key: "admin",
    label: "Admin",
    nav: [
      ["stats", "Dashboard"],
      ["patients", "Patients"],
      ["staff", "Doctors and staff"],
      ["sched", "Schedules"],
      ["appts", "Appointments"],
      ["bill", "Billing"],
      ["settings", "Settings"],
    ],
  },
  {
    key: "pharm",
    label: "Pharmacist",
    authRole: "pharmacist",
    nav: [
      ["dashboard", "Dashboard"],
      ["queue", "Prescription queue"],
      ["search", "Dispensing history"],
    ],
  },
];

const ICONS = {
  overview: Home,
  book: CalendarDays,
  track: ClipboardList,
  queue: ClipboardList,
  history: HeartPulse,
  rx: Pill,
  today: Home,
  dashboard: Home,
  patients: Users,
  consult: Stethoscope,
  stats: Home,
  staff: Users,
  sched: CalendarDays,
  appts: ClipboardList,
  bill: ClipboardList,
  settings: ClipboardList,
  notif: Bell,
  profile: Users,
  search: ClipboardList,
};

const EMPTY_DATA = {
  doctors: [],
  patients: [],
  staff: [],
  appointments: [],
  dashboardAppointments: [],
  prescriptions: [],
  invoices: [],
  notifications: [],
  history: [],
  queue: [],
  schedules: [],
  leaves: [],
  stats: null,
  pharmacyAnalytics: null,
  billing: null,
  settings: null,
  profile: null,
};

function api(method, path, body, token, params) {
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  return axios({
    method,
    url: `${API_BASE}${path}`,
    headers,
    data: body,
    params,
  }).then((response) => response.data);
}

function apiError(error) {
  return error.response?.data?.detail || error.message || "Request failed.";
}

function mediaUrl(path) {
  if (!path) return "";
  return /^https?:\/\//.test(path) ? path : `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

async function uploadAvatar(path, file, token) {
  const form = new FormData();
  form.append("file", file);
  const { data } = await axios.post(`${API_BASE}${path}`, form, {
    headers: { Authorization: `Bearer ${token}` },
  });
  return data;
}

function localDate(value = new Date()) {
  const offset = value.getTimezoneOffset() * 60000;
  return new Date(value.getTime() - offset).toISOString().slice(0, 10);
}

function displayDate(value) {
  return value ? new Date(`${String(value).slice(0, 10)}T00:00:00`).toLocaleDateString() : "—";
}

function displayTime(value) {
  return value ? String(value).slice(0, 5) : "—";
}

function displayStatus(value) {
  return String(value || "").replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function money(value) {
  return new Intl.NumberFormat(undefined, { style: "currency", currency: "INR" }).format(Number(value || 0));
}

function canRescheduleAppointment(appointment) {
  if (!["confirmed", "scheduled"].includes(String(appointment.status || "").toLowerCase())) return false;
  const start = new Date(`${appointment.appointment_date}T${String(appointment.start_time).slice(0, 5)}:00`);
  return start.getTime() - Date.now() > 60 * 60 * 1000;
}

function FeedbackPage({ token }) {
  const [rating, setRating] = useState("");
  const [comment, setComment] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [submitted, setSubmitted] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await api("post", "/feedback", {
        token,
        rating: Number(rating),
        comment: comment.trim() || null,
      });
      setSubmitted(true);
    } catch (requestError) {
      setError(apiError(requestError));
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="login-page">
      <section className="login-intro">
        <Logo />
        <h1>Clinova feedback</h1>
        <p>Tell us how your appointment went. Please do not include sensitive medical details.</p>
      </section>
      {submitted ? (
        <div className="login-form">
          <h2>Thank you for your feedback.</h2>
        </div>
      ) : (
        <form className="login-form" onSubmit={submit}>
          <h2>How was your appointment?</h2>
          <label>Rating
            <select required value={rating} onChange={(event) => setRating(event.target.value)}>
              <option value="">Select a rating</option>
              <option value="5">5 — Excellent</option>
              <option value="4">4 — Good</option>
              <option value="3">3 — Okay</option>
              <option value="2">2 — Could be better</option>
              <option value="1">1 — Poor</option>
            </select>
          </label>
          <label>Comment (optional)
            <textarea maxLength="1000" rows="5" value={comment} onChange={(event) => setComment(event.target.value)} />
          </label>
          {error && <p className="auth-error" role="alert">{error}</p>}
          <Button type="submit" loading={loading} disabled={loading || !token}>
            {loading ? "Submitting…" : "Submit feedback"}
          </Button>
        </form>
      )}
    </main>
  );
}

function Logo() {
  return (
    <a className="logo" href="#home">
      <span className="logo-mark"><HeartPulse size={21} /></span>
      Clinova
    </a>
  );
}

function Button({
  children,
  variant = "",
  size = "",
  className = "",
  loading = false,
  disabled = false,
  onClick,
  ...props
}) {
  const [clickPending, setClickPending] = useState(false);
  const busy = loading || clickPending;
  const handleClick = async (event) => {
    if (busy || disabled) return;
    setClickPending(true);
    try {
      const result = onClick?.(event);
      if (result && typeof result.then === "function") {
        await result;
      } else {
        await new Promise((resolve) => window.setTimeout(resolve, 300));
      }
    } finally {
      setClickPending(false);
    }
  };
  return (
    <button
      className={`btn ${variant} ${size} ${className}`.trim()}
      disabled={disabled || loading || (clickPending && props.type !== "submit")}
      aria-busy={busy || undefined}
      onClick={handleClick}
      {...props}
    >
      {busy && <LoaderCircle className="button-spinner" size={16} aria-hidden="true" />}
      {children}
    </button>
  );
}

function Status({ children }) {
  const value = String(children || "");
  const tone = ["confirmed", "checked_in", "completed", "dispensed", "paid"].includes(value)
    ? "ok"
    : ["waiting", "pending", "preparing", "notified"].includes(value)
      ? "wn"
      : value === "due" || value === "cancelled"
        ? "er"
        : "in";
  return <span className={`badge ${tone}`}>{displayStatus(value)}</span>;
}

function Card({ children, className = "" }) {
  return <section className={`card ${className}`}>{children}</section>;
}

function Empty({ message = "No records found." }) {
  return <Card><p className="muted">{message}</p></Card>;
}

function DoctorProfilePage({ token, profile, onUpdated }) {
  const [formKey, setFormKey] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (!saved) return undefined;
    const timeout = window.setTimeout(() => setSaved(false), 4000);
    return () => window.clearTimeout(timeout);
  }, [saved]);

  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    setSaved(false);
    const form = new FormData(event.currentTarget);
    const payload = {
      full_name: form.get("full_name"),
      email: form.get("email"),
      phone: form.get("phone") || null,
      specialty: form.get("specialty"),
      qualification: form.get("qualification") || null,
      opening_hours: form.get("opening_hours") || null,
      experience_years: form.get("experience_years") ? Number(form.get("experience_years")) : null,
      consultation_fee: form.get("consultation_fee"),
      room_no: form.get("room_no") || null,
    };
    const password = form.get("password");
    if (password) payload.password = password;
    try {
      const updated = await api("patch", "/doctors/me", payload, token);
      const avatar = form.get("profile_picture");
      if (avatar instanceof File && avatar.size > 0) {
        const uploaded = await uploadAvatar("/doctors/me/avatar", avatar, token);
        updated.profile_picture = uploaded.profile_picture;
      }
      onUpdated(updated);
      setFormKey((value) => value + 1);
      setNotice("");
      setSaved(true);
    } catch (requestError) {
      setError(apiError(requestError));
    } finally {
      setSaving(false);
    }
  };

  return <Card>
    <div className="row card-heading"><h3>My profile</h3></div>
    <div className="row">
      {profile.profile_picture ? (
        <img className="avatar" src={mediaUrl(profile.profile_picture)} alt={profile.full_name} style={{ width: 72, height: 72, objectFit: "cover" }} />
      ) : (
        <span className="avatar" style={{ width: 72, height: 72, fontSize: 28 }}>{profile.full_name?.charAt(0).toUpperCase()}</span>
      )}
      <div>
        <b>{profile.full_name}</b>
        <p className="muted">{profile.specialty}{profile.qualification ? ` · ${profile.qualification}` : ""}</p>
      </div>
    </div>
    <form key={formKey} className="form-grid" onSubmit={submit}>
      <label>Full name<input name="full_name" required defaultValue={profile.full_name} /></label>
      <label>Email<input name="email" type="email" required defaultValue={profile.email || ""} /></label>
      <label>Phone<input name="phone" defaultValue={profile.phone || ""} /></label>
      <label>Specialty<input name="specialty" required defaultValue={profile.specialty} /></label>
      <label>Qualification<input name="qualification" defaultValue={profile.qualification || ""} /></label>
      <label>Working hours<input name="opening_hours" defaultValue={profile.opening_hours || ""} placeholder="9:00 AM - 6:00 PM" /></label>
      <label>Experience (years)<input name="experience_years" type="number" min="0" defaultValue={profile.experience_years ?? ""} /></label>
      <label>Consultation fee<input name="consultation_fee" required defaultValue={String(profile.consultation_fee)} /></label>
      <label>Room number<input name="room_no" defaultValue={profile.room_no || ""} /></label>
      <label>Profile picture<input name="profile_picture" type="file" accept="image/*" /></label>
      <label>New password (optional)<input name="password" type="password" minLength={8} autoComplete="new-password" /></label>
      {error && <p className="auth-error" role="alert">{error}</p>}
      {notice && <p className="text-emerald-700" role="status">{notice}</p>}
      <Button type="submit" loading={saving} disabled={saving}>{saving ? "Saving…" : "Save profile"}</Button>
    </form>
    {saved && (
      <div className="profile-saved" role="status">
        <span className="profile-saved-check"><Check size={16} strokeWidth={3} /></span>
        Profile saved
      </div>
    )}
  </Card>;
}

function Table({ columns, rows, empty = "No records found." }) {
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>
          {rows.length ? rows.map((row, index) => (
            <tr key={row.key || index}>{row.cells.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}</tr>
          )) : <tr><td className="empty" colSpan={columns.length}>{empty}</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function Metric({ value, label }) {
  return <div className="card"><b>{value}</b><span>{label}</span></div>;
}

function AnalyticsPeriod({ value, onChange }) {
  return (
    <label className="analytics-period">
      Date range
      <select value={value} onChange={(event) => onChange(Number(event.target.value))}>
        <option value={7}>Last 7 days</option>
        <option value={30}>Last 30 days</option>
        <option value={90}>Last 90 days</option>
      </select>
    </label>
  );
}

function AnalyticsBarChart({ title, items, label, series }) {
  const maximum = Math.max(1, ...items.flatMap((item) => series.map(({ key }) => item[key] || 0)));
  return (
    <Card>
      <h3>{title}</h3>
      <div className="analytics-legend">
        {series.map((item) => (
          <span key={item.key}><i className={`analytics-swatch ${item.color}`} />{item.name}</span>
        ))}
      </div>
      {items.length ? items.map((item) => (
        <div className="analytics-chart-row" key={item.key || item.week_start || item.medicine_name}>
          <span className="analytics-chart-label">{label(item)}</span>
          <div className="analytics-chart-bars">
            {series.map((metric) => (
              <div className="analytics-chart-bar" key={metric.key}>
                <span className="analytics-bar-track">
                  <i className={metric.color} style={{ width: `${(item[metric.key] / maximum) * 100}%` }} />
                </span>
                <b>{item[metric.key] || 0}</b>
              </div>
            ))}
          </div>
        </div>
      )) : <p className="muted">No activity in this period.</p>}
    </Card>
  );
}

function App() {
  const [route, setRoute] = useState(() => window.location.hash.slice(1) || "home");
  const [token, setToken] = useState(() => localStorage.getItem("token"));
  const [user, setUser] = useState(null);
  const [data, setData] = useState(EMPTY_DATA);
  const [toast, setToast] = useState("");
  const [loading, setLoading] = useState(false);
  const [loginPhone, setLoginPhone] = useState("");
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginCode, setLoginCode] = useState("");
  const [loginOtpSent, setLoginOtpSent] = useState(false);
  const [signupForm, setSignupForm] = useState({
    full_name: "",
    phone: "",
    date_of_birth: "",
    gender: "",
    blood_group: "",
    email: "",
    password: "",
    specialty: "",
    qualification: "",
    experience_start_year: "",
    consultation_fee: "",
    room_no: "",
    joined_on: "",
  });
  const [selectedDoctor, setSelectedDoctor] = useState("");
  const [selectedDate, setSelectedDate] = useState("");
  const [selectedSlot, setSelectedSlot] = useState("");
  const [availableSlots, setAvailableSlots] = useState([]);
  const [search, setSearch] = useState("");
  const [patientSearch, setPatientSearch] = useState("");
  const [analyticsDays, setAnalyticsDays] = useState(30);
  const [selectedPatient, setSelectedPatient] = useState(null);
  const [selectedVisit, setSelectedVisit] = useState(null);
  const [selectedReason, setSelectedReason] = useState(null);
  const [consultationAppointment, setConsultationAppointment] = useState(null);
  const [activeConsultation, setActiveConsultation] = useState(null);
  const [prescriptionConsultationId, setPrescriptionConsultationId] = useState(null);
  const [editingDoctor, setEditingDoctor] = useState(null);
  const [rescheduleTarget, setRescheduleTarget] = useState(null);
  const [rescheduleDate, setRescheduleDate] = useState("");
  const [rescheduleTime, setRescheduleTime] = useState("");
  const [rescheduleError, setRescheduleError] = useState("");
  const [rescheduleBusy, setRescheduleBusy] = useState(false);

  const [portal, page] = route.split("-");
  const role = ROLES.find((item) => item.key === portal);
  const doctorProfile = data.doctors.find((doctor) => doctor.user_id === user?.id);

  const changeData = (key, value) => {
    setData((current) => ({ ...current, [key]: value }));
  };
  const notify = useCallback((message) => setToast(message), []);

  useEffect(() => {
    const updateRoute = () => setRoute(window.location.hash.slice(1) || "home");
    window.addEventListener("hashchange", updateRoute);
    return () => window.removeEventListener("hashchange", updateRoute);
  }, []);

  useEffect(() => {
    if (!toast) return undefined;
    const timeout = window.setTimeout(() => setToast(""), 3000);
    return () => window.clearTimeout(timeout);
  }, [toast]);

  useEffect(() => {
    if (!token) {
      setUser(null);
      return;
    }
    api("get", "/auth/me", undefined, token)
      .then(setUser)
      .catch(async () => {
        const rt = localStorage.getItem("refresh_token");
        if (rt) {
          try {
            const data = await api("post", "/auth/refresh", { refresh_token: rt });
            localStorage.setItem("token", data.access_token);
            localStorage.setItem("refresh_token", data.refresh_token);
            setToken(data.access_token);
            const u = await api("get", "/auth/me", undefined, data.access_token);
            setUser(u);
            return;
          } catch (e) { /* fall through */ }
        }
        localStorage.removeItem("token");
        localStorage.removeItem("refresh_token");
        setToken(null);
        setData(EMPTY_DATA);
        setToast("Your session expired. Please sign in again.");
      });
  }, [token]);

  const loadPageData = async () => {
    if (!token || !role || (role.authRole || role.key) !== user?.role) return;
    setLoading(true);
    try {
      if (role.key === "patient") {
        if (page === "overview") {
          const [profile, appointments, prescriptions, invoices, notifications, queue, doctors] = await Promise.all([
            api("get", "/patients/me/profile", undefined, token),
            api("get", "/appointments", undefined, token, { scope: "upcoming" }),
            api("get", "/patients/me/prescriptions", undefined, token),
            api("get", "/invoices", undefined, token),
            api("get", "/notifications", undefined, token, { limit: 5 }),
            api("get", "/appointments/queue", undefined, token),
            api("get", "/doctors"),
          ]);
          setData((current) => ({ ...current, profile, appointments, prescriptions, invoices, notifications, queue, doctors }));
        } else if (page === "book") {
          changeData("doctors", await api("get", "/doctors"));
        } else if (page === "track") {
          changeData("appointments", await api("get", "/appointments", undefined, token));
          changeData("doctors", await api("get", "/doctors"));
        } else if (page === "queue") {
          changeData("queue", await api("get", "/appointments/queue", undefined, token));
        } else if (page === "history") {
          changeData("history", await api("get", "/patients/me/history", undefined, token));
        } else if (page === "rx") {
          changeData("prescriptions", await api("get", "/patients/me/prescriptions", undefined, token));
        } else if (page === "bill") {
          changeData("invoices", await api("get", "/invoices", undefined, token));
        } else if (page === "notif") {
          changeData("notifications", await api("get", "/notifications", undefined, token));
        } else if (page === "profile") {
          changeData("profile", await api("get", "/patients/me/profile", undefined, token));
        }
      } else if (role.key === "doctor") {
        if (page === "patients") {
          const patients = await api(
            "get",
            "/patients/",
            undefined,
            token,
            patientSearch.trim() ? { search: patientSearch.trim() } : undefined,
          );
          changeData("patients", patients);
          return;
        }
        const [appointments, doctors, profile, notifications] = await Promise.all([
          api("get", "/appointments", undefined, token, { scope: "upcoming" }),
          api("get", "/doctors"),
          api("get", "/doctors/me", undefined, token),
          api("get", "/notifications", undefined, token, { limit: 50 }),
        ]);
        setData((current) => ({ ...current, appointments, doctors, profile, notifications }));
        const ownDoctor = doctors.find((doctor) => doctor.user_id === user.id);
        if (page === "dashboard") {
          const [dashboardAppointments, queue] = await Promise.all([
            api("get", "/appointments", undefined, token, { scope: "today" }),
            ownDoctor
              ? api("get", `/doctors/${ownDoctor.id}/queue`, undefined, token, { date: localDate() })
              : Promise.resolve([]),
          ]);
          setData((current) => ({ ...current, dashboardAppointments, queue }));
        }
        if (page === "queue" && ownDoctor) {
          changeData("queue", await api("get", `/doctors/${ownDoctor.id}/queue`, undefined, token, { date: localDate() }));
        }
      } else if (role.key === "admin") {
        if (page === "stats") {
          changeData("stats", await api("get", "/admin/analytics", undefined, token, { days: analyticsDays }));
        } else if (page === "patients") {
          changeData("patients", await api("get", "/admin/patients", undefined, token));
        } else if (page === "staff") {
          const [doctors, staff] = await Promise.all([
            api("get", "/admin/doctors", undefined, token),
            api("get", "/admin/staff", undefined, token),
          ]);
          setData((current) => ({ ...current, doctors, staff }));
        } else if (page === "sched") {
          changeData("doctors", await api("get", "/admin/doctors", undefined, token));
        } else if (page === "appts") {
          const [appointments, patients, doctors] = await Promise.all([
            api("get", "/appointments", undefined, token),
            api("get", "/admin/patients", undefined, token),
            api("get", "/admin/doctors", undefined, token),
          ]);
          setData((current) => ({ ...current, appointments, patients, doctors }));
        } else if (page === "bill") {
          changeData("billing", await api("get", "/admin/billing/totals", undefined, token));
        } else if (page === "settings") {
          changeData("settings", await api("get", "/admin/clinic-settings", undefined, token));
        }
      } else if (role.key === "pharm") {
        if (page === "dashboard") {
          changeData("pharmacyAnalytics", await api(
            "get",
            "/pharmacy/analytics",
            undefined,
            token,
            { days: analyticsDays },
          ));
        } else {
          const endpoint = page === "search" ? "/pharmacy/history" : "/pharmacy/queue";
          const prescriptions = await api("get", endpoint, undefined, token, search ? { search } : undefined);
          changeData("prescriptions", prescriptions);
        }
      }
    } catch (error) {
      notify(apiError(error));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadPageData();
  }, [portal, page, token, user?.id, search, patientSearch, analyticsDays]);

  useEffect(() => {
    if (portal !== "doctor" || page !== "dashboard" || !token) return undefined;
    const refresh = async () => {
      try {
        const [dashboardAppointments, appointments, queue] = await Promise.all([
          api("get", "/appointments", undefined, token, { scope: "today" }),
          api("get", "/appointments", undefined, token, { scope: "upcoming" }),
          doctorProfile
            ? api("get", `/doctors/${doctorProfile.id}/queue`, undefined, token, { date: localDate() })
            : Promise.resolve([]),
        ]);
        setData((current) => ({ ...current, dashboardAppointments, appointments, queue }));
      } catch (error) {
        notify(apiError(error));
      }
    };
    const interval = window.setInterval(refresh, 15000);
    return () => window.clearInterval(interval);
  }, [portal, page, token, doctorProfile?.id, notify]);

  useEffect(() => {
    if (portal !== "patient" || page !== "book" || !selectedDoctor || !selectedDate) {
      setAvailableSlots([]);
      return;
    }
    api("get", `/doctors/${selectedDoctor}/slots`, undefined, undefined, { date: selectedDate })
      .then((response) => setAvailableSlots(response.slots || []))
      .catch((error) => notify(apiError(error)));
  }, [portal, page, selectedDoctor, selectedDate]);

  const runAction = async (action, successMessage) => {
    setLoading(true);
    try {
      await action();
      if (successMessage) notify(successMessage);
      await loadPageData();
      return true;
    } catch (error) {
      notify(apiError(error));
      return false;
    } finally {
      setLoading(false);
    }
  };

  const login = async (event) => {
    event.preventDefault();
    setLoading(true);
    try {
      const response = await api("post", "/auth/login", { email: loginEmail, password: loginPassword });
      const requestedRole = ROLES.find((item) => item.key === page);
      if (response.role !== (requestedRole?.authRole || requestedRole?.key)) {
        notify(`These credentials are not for the ${requestedRole?.label || "selected"} portal.`);
        return;
      }
      localStorage.setItem("token", response.access_token);
      localStorage.setItem("refresh_token", response.refresh_token);
      setToken(response.access_token);
      setUser(null);
      setData(EMPTY_DATA);
      window.location.hash = `${page}-${ROLES.find((r) => r.key === page).nav[0][0]}`;
    } catch (error) {
      notify(apiError(error));
    } finally {
      setLoading(false);
    }
  };

  const sendOtp = async (event) => {
    event.preventDefault();
    setLoading(true);
    try {
      await api("post", "/auth/send-otp", { phone: loginPhone });
      setLoginOtpSent(true);
      notify("OTP sent. Check the backend terminal while in development.");
    } catch (error) {
      notify(apiError(error));
    } finally {
      setLoading(false);
    }
  };

  const verifyOtp = async (event) => {
    event.preventDefault();
    setLoading(true);
    try {
      const response = await api("post", "/auth/verify-otp", { phone: loginPhone, code: loginCode });
      localStorage.setItem("token", response.access_token);
      localStorage.setItem("refresh_token", response.refresh_token);
      setToken(response.access_token);
      setUser(null);
      setData(EMPTY_DATA);
      window.location.hash = "patient-overview";
    } catch (error) {
      notify(apiError(error));
    } finally {
      setLoading(false);
    }
  };

  const signup = async (event) => {
    event.preventDefault();
    setLoading(true);
    try {
      let endpoint;
      let payload;
      if (page === "patient") {
        endpoint = "/auth/patient/signup";
        payload = {
          full_name: signupForm.full_name,
          phone: signupForm.phone,
          date_of_birth: signupForm.date_of_birth,
          gender: signupForm.gender,
          blood_group: signupForm.blood_group || null,
        };
      } else if (page === "doctor") {
        endpoint = "/auth/doctor/signup";
        payload = {
          full_name: signupForm.full_name,
          email: signupForm.email,
          password: signupForm.password,
          phone: signupForm.phone || null,
          specialty: signupForm.specialty,
          qualification: signupForm.qualification || null,
          experience_start_year: Number(signupForm.experience_start_year),
          consultation_fee: Number(signupForm.consultation_fee),
          room_no: signupForm.room_no || null,
        };
      } else if (page === "pharm") {
        endpoint = "/auth/pharmacist/signup";
        payload = {
          full_name: signupForm.full_name,
          email: signupForm.email,
          password: signupForm.password,
          phone: signupForm.phone || null,
          joined_on: signupForm.joined_on || null,
        };
      } else {
        notify("Administrator accounts are provisioned by an existing administrator.");
        return;
      }
      const response = await api("post", endpoint, payload);
      if (page === "patient") setLoginPhone(signupForm.phone);
      window.location.hash = `login-${page}`;
      setLoginOtpSent(false);
      setLoginCode("");
      notify(response.message || "Account created. Sign in to continue.");
    } catch (error) {
      notify(apiError(error));
    } finally {
      setLoading(false);
    }
  };

  const logout = () => {
    localStorage.removeItem("token");
    setToken(null);
    setUser(null);
    setData(EMPTY_DATA);
    window.location.hash = "home";
  };

  const bookingSubmit = (event) => {
    event.preventDefault();
    if (!selectedDoctor || !selectedDate || !selectedSlot) {
      notify("Choose a doctor, date, and available time.");
      return;
    }
    const form = new FormData(event.currentTarget);
    runAction(async () => {
      await api("post", "/appointments", {
        doctor_id: Number(selectedDoctor),
        appointment_date: selectedDate,
        start_time: selectedSlot,
        reason: form.get("reason") || null,
      }, token);
      setSelectedSlot("");
      setAvailableSlots((slots) => slots.filter((slot) => slot !== selectedSlot));
    }, "Appointment booked.");
  };

  const cancelAppointment = (appointmentId) => runAction(
    () => api("delete", `/appointments/${appointmentId}`, undefined, token),
    "Appointment cancelled.",
  );

  const openReschedule = (appointment) => {
    setRescheduleTarget(appointment);
    setRescheduleDate(String(appointment.appointment_date));
    setRescheduleTime(String(appointment.start_time).slice(0, 5));
    setRescheduleError("");
  };

  const submitReschedule = async (event) => {
    event.preventDefault();
    if (!rescheduleTarget) return;
    setRescheduleBusy(true);
    setRescheduleError("");
    try {
      const updated = await api("post", `/appointments/${rescheduleTarget.id}/reschedule`, {
        appointment_date: rescheduleDate,
        start_time: `${rescheduleTime}:00`,
      }, token);
      changeData("appointments", data.appointments.map((item) => item.id === updated.id ? updated : item));
      setRescheduleTarget(null);
      notify("Appointment rescheduled.");
    } catch (error) {
      setRescheduleError(apiError(error));
    } finally {
      setRescheduleBusy(false);
    }
  };

  const payInvoice = (invoiceId) => runAction(
    () => api("post", `/invoices/${invoiceId}/pay`, { method: "upi" }, token),
    "Payment recorded.",
  );

const markRead = (notificationId) => runAction(
  async () => {
    await api("patch", `/notifications/${notificationId}/read`, {}, token);
    changeData("notifications", data.notifications.map((item) => (
      item.id === notificationId ? { ...item, is_read: true } : item
    )));
  },
  "Notification marked as read.",
);

  const startConsultation = async (appointmentId) => {
    const succeeded = await runAction(async () => {
      const consultation = await api("post", `/appointments/${appointmentId}/consultation/start`, {}, token);
      setActiveConsultation(consultation);
      setConsultationAppointment(appointmentId);
    }, "Consultation started.");
    if (succeeded) setConsultationAppointment(appointmentId);
  };

  const completeConsultation = (event) => {
    event.preventDefault();
    if (!activeConsultation || !consultationAppointment) return;
    const form = new FormData(event.currentTarget);
    runAction(async () => {
      const completed = await api("put", `/appointments/${consultationAppointment}/consultation`, {
        notes: form.get("notes") || null,
        diagnosis: form.get("diagnosis") || null,
        lab_recommendations: form.get("lab_recommendations") || null,
        follow_up_date: form.get("follow_up_date") || null,
      }, token);
      setPrescriptionConsultationId(completed.id);
      setActiveConsultation(null);
      setConsultationAppointment(null);
    }, "Consultation completed.");
  };

  const appointmentRows = (items, adminMode = false, actions = null) => {
    const patientNames = new Map(data.patients.map((item) => [item.id, item.full_name]));
    const doctorNames = new Map(data.doctors.map((item) => [item.id, item.full_name]));
    return items.map((item) => {
      const rowActions = [];
      if (adminMode && item.status === "confirmed") {
        rowActions.push(<Button key="checkin" size="small" onClick={() => runAction(
          () => api("post", `/admin/appointments/${item.id}/check-in`, {}, token),
          "Patient checked in.",
        )}>Check in</Button>);
      } else if (item.status === "confirmed" && portal === "patient") {
        if (actions?.onCancel) rowActions.push(<Button key="cancel" variant="ghost" size="small" onClick={() => actions.onCancel(item.id)}>Cancel</Button>);
        if (actions?.onReschedule && canRescheduleAppointment(item)) {
          rowActions.push(<Button key="reschedule" size="small" onClick={() => actions.onReschedule(item)}>Reschedule</Button>);
        }
      }
      return {
        key: item.id,
        cells: [
          `${displayDate(item.appointment_date)} ${displayTime(item.start_time)}`,
          adminMode ? patientNames.get(item.patient_id) || `Patient #${item.patient_id}` : doctorNames.get(item.doctor_id) || `Doctor #${item.doctor_id}`,
          <Status key="status">{item.status}</Status>,
          rowActions.length ? rowActions : "—",
        ],
      };
    });
  };

const FEATURES = [
  { title: "Book appointments", body: "Pick a doctor, date, and time slot in a few taps." },
  { title: "Live queue tracking", body: "See your token number and position in real time." },
  { title: "Digital prescriptions", body: "Doctors issue e-prescriptions you can share with any pharmacy." },
  { title: "Billing and invoices", body: "Clear invoices with UPI payment and outstanding-due tracking." },
  { title: "Medical history", body: "Your consultation notes and records stay in one place." },
  { title: "Role-based portals", body: "Separate dashboards for patients, doctors, staff, and pharmacists." },
];

const QUOTES = [
  { text: "Booking my appointment took under a minute. No more waiting on the phone.", author: "— R. Mehta, Patient" },
  { text: "The queue view helps me manage my day and run on time.", author: "— Dr. S. Rao, Doctor" },
  { text: "Invoices are clear and payments are instant. Front-desk work is much lighter.", author: "— A. Nair, Clinic Staff" },
];

const WHY = [
  "Built for small and mid-size clinics — simple by design.",
  "Patient, doctor, staff, and pharmacist portals in one platform.",
  "Real-time appointments, queue, and billing without extra staff.",
  "Works on any device with a browser — no app install needed.",
];

  const renderHome = () => (
    <div className="home">
      <nav className="home-nav">
        <Logo />
        <div className="nav-links">
          <a href="#features">Features</a>
          <a href="#departments">Departments</a>
          <a href="#contact">Contact</a>
        </div>
        <div className="nav-actions">
          <Button>Patient portal</Button>
          <Button variant="ghost">Doctor portal</Button>
        </div>
      </nav>

      <section className="hero">
        <div>
          <h1>Better care, simpler clinic.</h1>
          <p>Run appointments, queues, prescriptions, and billing from one place. Role-based portals for patients, doctors, staff, and pharmacists.</p>
          <div className="hero-actions">
            <Button>Patient portal</Button>
            <Button variant="ghost">Doctor portal</Button>
          </div>
        </div>
        <div className="hero-art">
          <video className="hero-video" src="/videos/consultation.mp4" autoPlay loop muted playsInline />
        </div>
      </section>

      <section className="home-stats" id="stats">
        <div className="stat-grid">
          {[
            { value: "10k+", label: "Patients served" },
            { value: "200+", label: "Doctors on board" },
            { value: "50k+", label: "Appointments booked" },
            { value: "24/7", label: "Queue tracking" },
          ].map((stat, index) => (
            <div className="stat-card" key={index}>
              <b>{stat.value}</b><span>{stat.label}</span>
            </div>
          ))}
        </div>
      </section>

      <section className="steps" id="how-it-works">
        <div className="two-col">
          <div>
            <h3 className="section-heading">How it works</h3>
            <p className="muted" style={{ maxWidth: "42ch" }}>From booking to billing in four simple steps.</p>
          </div>
          <div className="step-grid">
            {[
              { number: "01", title: "Book an appointment", body: "Pick your doctor, date, and time slot in a few taps." },
              { number: "02", title: "Track the live queue", body: "See your token number and position in real time." },
              { number: "03", title: "Consult & e-prescription", body: "Doctors issue digital prescriptions you can share anywhere." },
              { number: "04", title: "Pay & manage bills", body: "Clear invoices with UPI payment and due tracking." },
            ].map((step, index) => (
              <div className="step-card" key={index}>
                <span className="step-number">{step.number}</span>
                <h4>{step.title}</h4>
                <p className="muted">{step.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="features" id="features">
        <div className="two-col reverse">
          <div className="feature-grid">
            {FEATURES.map((feature, index) => (
              <div className="feature-card" key={index}>
                <h4>{feature.title}</h4>
                <p className="muted">{feature.body}</p>
              </div>
            ))}
          </div>
          <div>
            <h3 className="section-heading">Features</h3>
            <p className="muted" style={{ maxWidth: "42ch" }}>Everything a modern clinic needs, built to stay out of your way.</p>
          </div>
        </div>
      </section>
      <section className="quotes alt">
        <div className="two-col">
          <div>
            <h3 className="section-heading">What clinics say</h3>
            <p className="muted" style={{ maxWidth: "42ch" }}>Hear from the people who run their clinics on Clinova every day.</p>
          </div>
          <div className="quote-cards">
            {QUOTES.map((quote, index) => (
              <div className="quote-card" key={index}>
                <p>"{quote.text}"</p>
                <span className="muted">{quote.author}</span>
              </div>
            ))}
          </div>
        </div>
      </section>
      <section className="why-us alt">
        <div className="two-col">
          <div>
            <h3 className="section-heading">Why Clinova</h3>
            <p className="muted" style={{ maxWidth: "42ch" }}>Built for small and mid-size clinics — simple by design.</p>
          </div>
          <div className="why-grid">
            {WHY.map((reason, index) => (
              <div className="why-card" key={index}>
                <span className="why-badge">{index + 1}</span>
                <p>{reason}</p>
              </div>
            ))}
          </div>
        </div>
      </section>
      <section className="portals">
        <h3 className="section-heading">Choose your portal</h3>
        <div className="role-cards">
          {ROLES.map((item) => (
            <div className="role-card" key={item.key}>
              <span className="avatar role-avatar">{item.label[0]}</span>
              <h3>{item.label}</h3>
              <a className="teal-text" href={`#login-${item.key}`}>Sign in</a>
              {item.key !== "admin" ? (
                <a className="teal-text" href={`#signup-${item.key}`}>Sign up</a>
              ) : (
                <small className="muted">Accounts are provisioned by an administrator.</small>
              )}
            </div>
          ))}
        </div>
      </section>

      <section className="dark-footer">
        <div className="footer-quote">
          <p>"Caring for every patient, every visit, every day — because your health is our promise."</p>
          <span className="footer-quote-author">— Clinova Care Team</span>
        </div>
        <div className="footer-grid">
          <div className="footer-col">
            <h4>About us</h4>
            <p className="muted">Clinova is a smart clinic management platform built for small and mid-size clinics. Simple by design, powerful by choice.</p>
          </div>
          <div className="footer-col">
            <h4>Departments</h4>
            <ul className="footer-list">
              <li><a href="#">Cardiology</a></li>
              <li><a href="#">Dentistry</a></li>
              <li><a href="#">Pediatrics</a></li>
              <li><a href="#">Orthopedics</a></li>
              <li><a href="#">Gynecology</a></li>
              <li><a href="#">General Medicine</a></li>
            </ul>
          </div>
          <div className="footer-col">
            <h4>Contact</h4>
            <ul className="footer-list">
              <li><a href="#">clinova@example.com</a></li>
              <li><a href="#">+91 90000 00000</a></li>
              <li><a href="#">124 Health Street, Medical City</a></li>
              <li><a href="#">Mon–Sat, 9:00 AM – 6:00 PM</a></li>
            </ul>
          </div>
        </div>
        <div className="footer-bottom">© {new Date().getFullYear()} Clinova. Smart clinic management platform.</div>
      </section>
    </div>
  );

  const renderLogin = () => {
    const loginRole = ROLES.find((item) => item.key === page);
    if (!loginRole) return renderHome();
    const isSignup = portal === "signup";
    const isPatient = loginRole.key === "patient";
    const signupField = (key) => (event) => setSignupForm((current) => ({ ...current, [key]: event.target.value }));
    if (isSignup && loginRole.key === "admin") {
      return (
        <div className="login-page">
          <section className="login-intro"><Logo /><h1>Administrator accounts</h1></section>
          <div className="login-form">
            <h2>Admin signup is managed by your clinic.</h2>
            <p className="muted">Contact an existing administrator to have an account provisioned.</p>
            <a href="#login-admin">Go to admin sign in</a>
            <a href="#home">Home</a>
          </div>
        </div>
      );
    }
    return (
      <div className="login-page">
        <section className="login-intro">
          <Logo />
          <h1>{loginRole.label} {isSignup ? "sign up" : "sign in"}</h1>
          <p>{isSignup ? "Create your clinic account." : "Use your registered clinic account."}</p>
        </section>
        <form className="login-form" onSubmit={isSignup ? signup : (isPatient ? (loginOtpSent ? verifyOtp : sendOtp) : login)}>
          {isSignup && page === "patient" ? (
            <>
              <h2>Patient details</h2>
              <label>Full name
                <input autoComplete="name" minLength="2" maxLength="120" required value={signupForm.full_name} onChange={signupField("full_name")} />
              </label>
              <label>Mobile number (include country code)
                <input type="tel" autoComplete="tel" pattern="[+][1-9][0-9]{7,14}" placeholder="+919000000000" minLength="9" maxLength="16" title="Include + and your country code." required value={signupForm.phone} onChange={signupField("phone")} />
              </label>
              <label>Date of birth
                <input type="date" max={new Date().toISOString().slice(0, 10)} required value={signupForm.date_of_birth} onChange={signupField("date_of_birth")} />
              </label>
              <label>Gender
                <select required value={signupForm.gender} onChange={signupField("gender")}>
                  <option value="">Select gender</option>
                  <option value="female">Female</option>
                  <option value="male">Male</option>
                  <option value="other">Other</option>
                  <option value="prefer not to say">Prefer not to say</option>
                </select>
              </label>
              <label>Blood group (optional)
                <input maxLength="5" value={signupForm.blood_group} onChange={signupField("blood_group")} />
              </label>
              <Button type="submit" loading={loading} disabled={loading}>{loading ? "Creating account…" : "Create patient account"}</Button>
            </>
          ) : isSignup && page === "doctor" ? (
            <>
              <h2>Doctor details</h2>
              <label>Full name
                <input autoComplete="name" minLength="2" maxLength="120" required value={signupForm.full_name} onChange={signupField("full_name")} />
              </label>
              <label>Email
                <input type="email" autoComplete="email" required value={signupForm.email} onChange={signupField("email")} />
              </label>
              <label>Password
                <input type="password" autoComplete="new-password" minLength="8" maxLength="72" required value={signupForm.password} onChange={signupField("password")} />
              </label>
              <label>Phone (optional)
                <input type="tel" autoComplete="tel" maxLength="20" value={signupForm.phone} onChange={signupField("phone")} />
              </label>
              <label>Specialty
                <input maxLength="100" required value={signupForm.specialty} onChange={signupField("specialty")} />
              </label>
              <label>Qualification (optional)
                <input maxLength="255" value={signupForm.qualification} onChange={signupField("qualification")} />
              </label>
              <label>Experience start year
                <input type="number" min="1900" max={new Date().getFullYear()} required value={signupForm.experience_start_year} onChange={signupField("experience_start_year")} />
              </label>
              <label>Consultation fee
                <input type="number" min="0" step="0.01" required value={signupForm.consultation_fee} onChange={signupField("consultation_fee")} />
              </label>
              <label>Room number (optional)
                <input maxLength="20" value={signupForm.room_no} onChange={signupField("room_no")} />
              </label>
              <Button type="submit" loading={loading} disabled={loading}>{loading ? "Creating account…" : "Create doctor account"}</Button>
            </>
          ) : isSignup && page === "pharm" ? (
            <>
              <h2>Pharmacist details</h2>
              <label>Full name
                <input autoComplete="name" minLength="2" maxLength="120" required value={signupForm.full_name} onChange={signupField("full_name")} />
              </label>
              <label>Email
                <input type="email" autoComplete="email" required value={signupForm.email} onChange={signupField("email")} />
              </label>
              <label>Password
                <input type="password" autoComplete="new-password" minLength="8" maxLength="72" required value={signupForm.password} onChange={signupField("password")} />
              </label>
              <label>Phone (optional)
                <input type="tel" autoComplete="tel" maxLength="20" value={signupForm.phone} onChange={signupField("phone")} />
              </label>
              <label>Joined on (optional)
                <input type="date" value={signupForm.joined_on} onChange={signupField("joined_on")} />
              </label>
              <Button type="submit" loading={loading} disabled={loading}>{loading ? "Creating account…" : "Create pharmacist account"}</Button>
            </>
          ) : isPatient ? (
            <>
              <h2>Sign in</h2>
              <label>Mobile number
                <input type="tel" autoComplete="tel" pattern="[+][1-9][0-9]{7,14}" placeholder="+919000000000" title="Include + and your country code." required value={loginPhone} onChange={(event) => setLoginPhone(event.target.value)} />
              </label>
              {loginOtpSent && <label>6-digit OTP
                <input
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength="6"
                  pattern="[0-9]{6}"
                  required
                  value={loginCode}
                  onChange={(event) => setLoginCode(event.target.value)}
                />
              </label>}
              <Button type="submit" loading={loading} disabled={loading || !loginPhone || (loginOtpSent && loginCode.length !== 6)}>
                {loading ? "Please wait…" : loginOtpSent ? "Verify and continue" : "Send OTP"}
              </Button>
              {loginOtpSent && <Button className="link-button" type="button" onClick={() => { setLoginOtpSent(false); setLoginCode(""); }}>Use a different number</Button>}
            </>
          ) : (
            <>
              <h2>Sign in</h2>
              <label>Email
                <input type="email" autoComplete="username" required value={loginEmail} onChange={(event) => setLoginEmail(event.target.value)} />
              </label>
              <label>Password
                <input type="password" autoComplete="current-password" required value={loginPassword} onChange={(event) => setLoginPassword(event.target.value)} />
              </label>
              <Button type="submit" loading={loading} disabled={loading}>{loading ? "Signing in…" : "Sign in"}</Button>
            </>
          )}
          <p className="switch-portals">
            {isSignup ? "Already registered? " : loginRole.key !== "admin" ? "New here? " : ""}
            {loginRole.key !== "admin" && (
              isSignup
                ? <a href={`#login-${loginRole.key}`}>Sign in</a>
                : <a href={`#signup-${loginRole.key}`}>Sign up</a>
            )}
            {" "}Other portals: {ROLES.filter((item) => item.key !== loginRole.key).map((item) => (
              <a href={`#login-${item.key}`} key={item.key}>{item.label}</a>
            ))}
            <a href="#home">Home</a>
          </p>
        </form>
      </div>
    );
  };

  const renderPatientPage = () => {
    const upcoming = data.appointments.filter((item) => !["cancelled", "completed"].includes(item.status));
    const activePrescriptions = data.prescriptions.flatMap((group) => group.medicines || []).filter((item) => item.status !== "dispensed").length;
    const dueAmount = data.invoices.filter((invoice) => invoice.status === "due").reduce((sum, invoice) => sum + Number(invoice.total_amount), 0);

    if (page === "overview") return <>
      <div className="metrics">
        <Metric value={upcoming.length} label="Upcoming appointments" />
        <Metric value={activePrescriptions} label="Active prescriptions" />
        <Metric value={money(dueAmount)} label="Outstanding invoices" />
      </div>
      <Card><h3>Upcoming appointments</h3><Table
        columns={["Date and time", "Doctor", "Status"]}
        rows={appointmentRows(upcoming)}
      /></Card>
      <Card><h3>Queue</h3><Table columns={["Doctor", "Token", "Position", "Status"]} rows={data.queue.map((item) => ({
        key: item.appointment_id,
        cells: [item.doctor_name, item.token_no, item.queue_position, <Status key="queue-status">{item.status}</Status>],
      }))} /></Card>
    </>;

    if (page === "book") return <Card><h3>Book an appointment</h3>
      {!data.doctors.length ? <Empty message="No active doctors are available." /> : (
        <form onSubmit={bookingSubmit}>
          <div className="form-grid">
            <label>Doctor
              <select required value={selectedDoctor} onChange={(event) => { setSelectedDoctor(event.target.value); setSelectedSlot(""); }}>
                <option value="">Select a doctor</option>
                {data.doctors.map((doctor) => <option value={doctor.id} key={doctor.id}>{doctor.full_name} — {doctor.specialty}</option>)}
              </select>
            </label>
            <label>Date
              <input type="date" min={localDate()} required value={selectedDate} onChange={(event) => { setSelectedDate(event.target.value); setSelectedSlot(""); }} />
            </label>
          </div>
          {selectedDoctor && <div className="chips">
            {availableSlots.length ? availableSlots.map((slot) => (
              <Button type="button" className={selectedSlot === slot ? "selected" : ""} key={slot} onClick={() => setSelectedSlot(slot)}>{slot}</Button>
            )) : <p className="muted">No available times for this date.</p>}
          </div>}
          <label>Reason for visit
            <textarea name="reason" maxLength="255" rows="3" />
          </label>
          <Button type="submit" loading={loading} disabled={loading || !selectedSlot}>Book appointment</Button>
        </form>
      )}
    </Card>;

    if (page === "track") return <>
      <Card><h3>My appointments</h3>
        <Table columns={["Date and time", "Doctor", "Status", "Action"]}
          rows={appointmentRows(data.appointments, false, { onReschedule: openReschedule, onCancel: cancelAppointment })} />
      </Card>
      {rescheduleTarget && <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Reschedule appointment">
        <div className="modal-card">
          <div className="row card-heading">
            <h3>Reschedule appointment</h3>
            <Button variant="ghost" size="small" onClick={() => setRescheduleTarget(null)}>Close</Button>
          </div>
          <p className="muted">
            {(data.doctors.find((doctor) => doctor.id === rescheduleTarget.doctor_id)?.full_name || "Doctor")} · Current:{" "}
            {displayDate(rescheduleTarget.appointment_date)} {displayTime(rescheduleTarget.start_time)}
          </p>
          <form className="form-grid" onSubmit={submitReschedule}>
            <label>New date<input type="date" required min={localDate()} value={rescheduleDate} onChange={(event) => setRescheduleDate(event.target.value)} /></label>
            <label>New time<input type="time" required value={rescheduleTime} onChange={(event) => setRescheduleTime(event.target.value)} /></label>
            {rescheduleError && <p className="auth-error" role="alert">{rescheduleError}</p>}
            <Button type="submit" loading={rescheduleBusy} disabled={rescheduleBusy}>{rescheduleBusy ? "Rescheduling…" : "Confirm reschedule"}</Button>
          </form>
        </div>
      </div>}
    </>;

    if (page === "queue") return <Card><h3>My queue</h3>
      <Table columns={["Doctor", "Date", "Token", "Position", "Patients ahead", "Status"]} rows={data.queue.map((item) => ({
        key: item.appointment_id,
        cells: [item.doctor_name, displayDate(item.appointment_date), item.token_no, item.queue_position, item.patients_ahead, <Status key="status">{item.status}</Status>],
      }))} />
    </Card>;

    if (page === "history") return <Card><h3>Consultation history</h3>
      <Table columns={["Date", "Diagnosis", "Notes", "Lab recommendations", "Follow-up"]} rows={data.history.map((item) => ({
        key: item.id,
        cells: [displayDate(item.appointment_date), item.diagnosis || "—", item.notes || "—", item.lab_recommendations || "—", displayDate(item.follow_up_date)],
      }))} />
    </Card>;

    if (page === "rx") return data.prescriptions.length ? data.prescriptions.map((group) => (
      <Card key={group.consultation_id}>
        <h3>{displayDate(group.appointment_date)} · {group.doctor_name}</h3>
        {(group.medicines || []).map((medicine) => <div className="row" key={medicine.prescription_id}>
          <span><b>{medicine.medicine_name}</b> {medicine.strength || ""}<br /><small>{medicine.dosage}{medicine.duration_days ? ` · ${medicine.duration_days} days` : ""} {medicine.instructions ? ` · ${medicine.instructions}` : ""}</small></span>
          <Status>{medicine.status}</Status>
        </div>)}
      </Card>
    )) : <Empty message="No prescriptions found." />;

    if (page === "bill") return <Card><h3>Invoices</h3>
      <Table columns={["Invoice", "Issued", "Due date", "Amount", "Status", "Action"]} rows={data.invoices.map((invoice) => ({
        key: invoice.id,
        cells: [invoice.invoice_no, displayDate(invoice.issued_at), displayDate(invoice.due_date), money(invoice.total_amount), <Status key="status">{invoice.status}</Status>, invoice.status === "due" ? <Button key="pay" size="small" disabled={loading} onClick={() => payInvoice(invoice.id)}>Pay</Button> : "—"],
      }))} />
    </Card>;

    if (page === "notif") return data.notifications.length ? <Card><h3>Notifications</h3>
      {data.notifications.map((item) => <div className="row" key={item.id}>
        <span><b>{item.title}</b><br />{item.message}<br /><small>{new Date(item.created_at).toLocaleString()}</small></span>
        {item.is_read ? <Status>read</Status> : <Button size="small" variant="ghost" onClick={() => markRead(item.id)}>Mark read</Button>}
      </div>)}
    </Card> : <Empty message="No notifications." />;

    if (page === "profile" && data.profile) return <Card><h3>My profile</h3>
      <form onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        runAction(async () => {
          const fields = ["full_name", "phone", "email", "date_of_birth", "gender", "blood_group", "address", "emergency_contact_name", "emergency_contact_phone"];
          const payload = Object.fromEntries(fields.map((field) => [field, form.get(field) || null]));
          changeData("profile", await api("patch", "/patients/me/profile", payload, token));
        }, "Profile updated.");
      }}>
        <div className="form-grid">
          {[
            ["full_name", "Full name"],
            ["phone", "Phone"],
            ["email", "Email"],
            ["date_of_birth", "Date of birth"],
            ["gender", "Gender"],
            ["blood_group", "Blood group"],
            ["emergency_contact_name", "Emergency contact"],
            ["emergency_contact_phone", "Emergency phone"],
          ].map(([field, label]) => <label key={field}>{label}
            <input name={field} type={field === "email" ? "email" : field === "date_of_birth" ? "date" : "text"} defaultValue={data.profile[field] || ""} />
          </label>)}
        </div>
        <label>Address<textarea name="address" rows="3" defaultValue={data.profile.address || ""} /></label>
        <Button type="submit" loading={loading} disabled={loading}>Save profile</Button>
      </form>
    </Card>;
    return <Empty />;
  };

  const renderDoctorPage = () => {
    if (page === "dashboard") {
      const today = localDate();
      const todayAppointments = data.dashboardAppointments || [];
      const upcomingAppointments = data.appointments.filter((item) => {
        if (["cancelled", "canceled", "completed"].includes(item.status)) return false;
        const startsAt = new Date(`${item.appointment_date}T${String(item.start_time).slice(0, 5)}:00`);
        return startsAt >= new Date();
      });
      const queue = data.queue || [];
      const statusSummary = [
        ["Scheduled", todayAppointments.filter((item) => item.status === "scheduled").length],
        ["Checked in", todayAppointments.filter((item) => item.status === "checked_in").length],
        ["In consultation", todayAppointments.filter((item) => item.status === "in_consultation").length],
        ["Completed", todayAppointments.filter((item) => item.status === "completed").length],
      ];
      const maxStatusCount = Math.max(1, ...statusSummary.map(([, count]) => count));
      const calendarDays = Array.from({ length: 7 }, (_, offset) => {
        const day = new Date();
        day.setDate(day.getDate() + offset);
        const date = localDate(day);
        return {
          date,
          label: day.toLocaleDateString(undefined, { weekday: "short", day: "numeric" }),
          appointments: data.appointments.filter((item) => item.appointment_date === date),
        };
      });

      return <>
        <div className="metrics">
          <Metric value={todayAppointments.length} label="Today's appointments" />
          <Metric value={upcomingAppointments.length} label="Upcoming appointments" />
          <Metric value={queue.length} label="Patients in queue" />
          <Metric value={todayAppointments.filter((item) => item.status === "completed").length} label="Completed today" />
        </div>
        <div className="two-col">
          <Card>
            <h3>Daily appointment statistics</h3>
            {statusSummary.map(([label, count]) => (
              <div className="load-row" key={label}>
                <div className="row"><span>{label}</span><b>{count}</b></div>
                <span className="load-bar">
                  <i style={{ width: `${(count / maxStatusCount) * 100}%` }} />
                </span>
              </div>
            ))}
          </Card>
          <Card>
            <div className="row card-heading">
              <h3>Live patient queue</h3>
              <Button variant="ghost" size="small" onClick={loadPageData}>Refresh</Button>
            </div>
            <p className="muted">Updates automatically every 15 seconds.</p>
            {queue.length === 0 ? <p className="muted">No patients are checked in.</p> : queue.map((item) => (
              <div className="row" key={item.appointment_id}>
                <span>#{item.token_no} · {item.patient_name}</span>
                <Status>{item.status}</Status>
              </div>
            ))}
          </Card>
        </div>
        <Card>
          <div className="row card-heading">
            <h3>Appointment calendar · next 7 days</h3>
            <Button variant="ghost" size="small" onClick={() => { window.location.hash = "doctor-today"; }}>Manage appointments</Button>
          </div>
          <div className="two-col">
            {calendarDays.map((day) => (
              <div className="card" key={day.date}>
                <b>{day.label}</b>
                {day.appointments.length === 0 ? <p className="muted">No appointments</p> : day.appointments.map((item) => (
                  <div className="row" key={item.id}>
                    <span>{displayTime(item.start_time)} · {item.patient_name || `Patient #${item.patient_id}`}</span>
                    <Status>{item.status}</Status>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </Card>
        <Card>
          <div className="row card-heading">
            <h3>Today's appointments · {displayDate(today)}</h3>
            <Button variant="ghost" size="small" onClick={() => { window.location.hash = "doctor-consult"; }}>Manage consultation status</Button>
          </div>
          <Table columns={["Time", "Patient", "Reason", "Status", "Action"]} rows={todayAppointments.map((item) => ({
            key: item.id,
            cells: [
              displayTime(item.start_time),
              item.patient_name || `Patient #${item.patient_id}`,
              item.reason || "—",
              <Status key="status">{item.status}</Status>,
              <Button key="manage" variant="ghost" size="small" onClick={() => { window.location.hash = "doctor-consult"; }}>Manage</Button>,
            ],
          }))} />
        </Card>
        <Card>
          <h3>Upcoming appointments</h3>
          <Table columns={["Date and time", "Patient", "Reason", "Status"]} rows={upcomingAppointments.slice(0, 8).map((item) => ({
            key: item.id,
            cells: [
              `${displayDate(item.appointment_date)} ${displayTime(item.start_time)}`,
              item.patient_name || `Patient #${item.patient_id}`,
              item.reason || "—",
              <Status key="status">{item.status}</Status>,
            ],
          }))} />
        </Card>
      </>;
    }

    if (page === "today") return <>
      <Card><h3>Upcoming appointments</h3>
      <Table columns={["Date and time", "Patient", "Visit type", "Reason", "History", "Status"]} rows={data.appointments
        .filter((item) => !["cancelled", "completed"].includes(item.status))
        .map((item) => ({
        key: item.id,
        cells: [
          `${displayDate(item.appointment_date)} ${displayTime(item.start_time)}`,
          item.patient_name || `Patient #${item.patient_id}`,
          item.is_new_patient ? <Status key="type">New patient</Status> : <Status key="type">Returning patient</Status>,
          item.reason
            ? <Button key="reason" variant="ghost" size="small" onClick={() => setSelectedReason(item)}>Why visiting?</Button>
            : "Not provided",
          !item.is_new_patient ? <Button key="history" variant="ghost" size="small" onClick={() => runAction(
            async () => {
              const history = await api("get", `/patients/${item.patient_id}/history`, undefined, token);
              setSelectedPatient(item.patient_id);
              setSelectedVisit(item);
              changeData("history", history);
            },
            null,
          )}>View history</Button> : "—",
          <Status key="status">{item.status}</Status>,
        ],
      }))} />
      </Card>
      {selectedReason && <Card>
        <div className="row card-heading">
          <h3>Reason for visit · {selectedReason.patient_name}</h3>
          <Button variant="ghost" size="small" onClick={() => setSelectedReason(null)}>Close</Button>
        </div>
        <p>{selectedReason.reason}</p>
      </Card>}
      {selectedPatient && <Card>
        <div className="row card-heading">
          <h3>Last 10 visits · {selectedVisit?.patient_name || `Patient #${selectedPatient}`}</h3>
          <Button variant="ghost" size="small" onClick={() => { setSelectedPatient(null); setSelectedVisit(null); changeData("history", []); }}>Close</Button>
        </div>
        {data.history.length ? data.history.map((visit) => (
          <section className="card" key={visit.id}>
            <div className="row"><b>{displayDate(visit.appointment_date)}</b><span>{visit.diagnosis || "No diagnosis recorded"}</span></div>
            <p><b>Doctor notes:</b> {visit.notes || "No notes recorded."}</p>
            {visit.lab_recommendations && <p><b>Lab recommendations:</b> {visit.lab_recommendations}</p>}
            {visit.prescriptions?.length > 0 && <>
              <b>Prescription</b>
              <Table columns={["Medicine", "Strength", "Dosage", "Duration", "Instructions", "Status"]} rows={visit.prescriptions.map((prescription) => ({
                key: prescription.prescription_id,
                cells: [
                  prescription.medicine_name,
                  prescription.strength || "—",
                  prescription.dosage,
                  prescription.duration_days ? `${prescription.duration_days} days` : "—",
                  prescription.instructions || "—",
                  <Status key="status">{prescription.status}</Status>,
                ],
              }))} />
            </>}
          </section>
        )) : <p className="muted">No completed visits recorded.</p>}
      </Card>}
    </>;

    if (page === "queue") return <Card><h3>Checked-in queue</h3>
      <Table columns={["Token", "Patient", "Time", "Status"]} rows={data.queue.map((item) => ({
        key: item.appointment_id,
        cells: [item.token_no, item.patient_name, displayTime(item.start_time), <Status key="status">{item.status}</Status>],
      }))} />
    </Card>;

    if (page === "patients") return <>
      <Card>
        <h3>Search patient history</h3>
        <label>
          Search by patient name
          <input
            className="search-input"
            type="search"
            value={patientSearch}
            onChange={(event) => setPatientSearch(event.target.value)}
            placeholder="Enter a patient name"
          />
        </label>
        <Table columns={["Patient", "Email", "Phone", "History"]} rows={data.patients.map((patient) => ({
          key: patient.id,
          cells: [
            patient.full_name,
            patient.email,
            patient.phone || "—",
            <Button key="history" variant="ghost" size="small" onClick={() => runAction(async () => {
              const history = await api("get", `/patients/${patient.id}/history`, undefined, token);
              setSelectedPatient(patient.id);
              setSelectedVisit({ patient_name: patient.full_name });
              changeData("history", history);
            }, null)}>View history</Button>,
          ],
        }))} empty={patientSearch ? "No patients match that name." : "No patients found."} />
      </Card>
      <Card><h3>Upcoming patients</h3>
        <Table columns={["Date and time", "Patient", "Visit type", "Reason", "History"]} rows={data.appointments
          .filter((item) => !["cancelled", "completed"].includes(item.status))
          .map((item) => ({
            key: item.id,
            cells: [
              `${displayDate(item.appointment_date)} ${displayTime(item.start_time)}`,
              item.patient_name || `Patient #${item.patient_id}`,
              item.is_new_patient ? "New patient" : "Returning patient",
              item.reason
                ? <Button key="reason" variant="ghost" size="small" onClick={() => setSelectedReason(item)}>Why visiting?</Button>
                : "Not provided",
              !item.is_new_patient ? <Button key="history" variant="ghost" size="small" onClick={() => runAction(async () => {
                const history = await api("get", `/patients/${item.patient_id}/history`, undefined, token);
                setSelectedPatient(item.patient_id);
                setSelectedVisit(item);
                changeData("history", history);
              }, null)}>View history</Button> : "—",
            ],
          }))} />
      </Card>
      {selectedReason && <Card><div className="row card-heading"><h3>Reason for visit · {selectedReason.patient_name}</h3><Button variant="ghost" size="small" onClick={() => setSelectedReason(null)}>Close</Button></div><p>{selectedReason.reason}</p></Card>}
      {selectedPatient && <Card>
        <div className="row card-heading"><h3>Last 10 visits · {selectedVisit?.patient_name || `Patient #${selectedPatient}`}</h3><Button variant="ghost" size="small" onClick={() => { setSelectedPatient(null); setSelectedVisit(null); changeData("history", []); }}>Close</Button></div>
        {data.history.length ? data.history.map((visit) => <section className="card" key={visit.id}>
          <div className="row"><b>{displayDate(visit.appointment_date)}</b><span>{visit.diagnosis || "No diagnosis recorded"}</span></div>
          <p><b>Doctor notes:</b> {visit.notes || "No notes recorded."}</p>
          {visit.lab_recommendations && <p><b>Lab recommendations:</b> {visit.lab_recommendations}</p>}
          {visit.prescriptions?.length > 0 && <Table columns={["Medicine", "Strength", "Dosage", "Duration", "Instructions", "Status"]} rows={visit.prescriptions.map((prescription) => ({
            key: prescription.prescription_id,
            cells: [prescription.medicine_name, prescription.strength || "—", prescription.dosage, prescription.duration_days ? `${prescription.duration_days} days` : "—", prescription.instructions || "—", <Status key="status">{prescription.status}</Status>],
          }))} />}
        </section>) : <p className="muted">No completed visits recorded.</p>}
      </Card>}
    </>;

    if (page === "consult") {
      const ready = data.appointments.filter((item) => ["checked_in", "in_consultation"].includes(item.status));
      return <>
        <Card><h3>Checked-in appointments</h3>
          <Table columns={["Appointment", "Patient ID", "Status", "Action"]} rows={ready.map((item) => ({
            key: item.id,
            cells: [`${displayDate(item.appointment_date)} ${displayTime(item.start_time)}`, item.patient_id, <Status key="status">{item.status}</Status>, item.status === "checked_in"
              ? <Button key="start" size="small" onClick={() => startConsultation(item.id)}>Start consultation</Button>
              : <div key="consult-actions" className="actions">
                {item.status === "in_consultation" && <Button size="small" onClick={() => runAction(async () => {
                  const consultation = await api("get", `/appointments/${item.id}/consultation`, undefined, token);
                  setActiveConsultation(consultation);
                  setConsultationAppointment(item.id);
                }, "Consultation loaded.")}>Continue</Button>}
                {item.status === "completed" && <Button variant="ghost" size="small" onClick={() => runAction(async () => {
                  const consultation = await api("get", `/appointments/${item.id}/consultation`, undefined, token);
                  setPrescriptionConsultationId(consultation.id);
                }, "Consultation loaded for prescription.")}>Add prescription</Button>}
              </div>],
          }))} />
        </Card>
        {activeConsultation && <Card><h3>Consultation notes</h3>
          <form onSubmit={completeConsultation}>
            <label>Diagnosis<input name="diagnosis" maxLength="255" /></label>
            <label>Notes<textarea name="notes" rows="4" /></label>
            <label>Lab recommendations<textarea name="lab_recommendations" rows="3" /></label>
            <label>Follow-up date<input type="date" name="follow_up_date" min={localDate()} /></label>
            <Button type="submit" loading={loading} disabled={loading}>Save and complete</Button>
          </form>
        </Card>}
        {prescriptionConsultationId && <Card><h3>Add medicine</h3>
          <form onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const formElement = event.currentTarget;
            runAction(async () => {
              await api("post", `/consultations/${prescriptionConsultationId}/prescriptions`, {
                items: [{
                  medicine_name: form.get("medicine_name"),
                  strength: form.get("strength") || null,
                  dosage: form.get("dosage"),
                  duration_days: form.get("duration_days") ? Number(form.get("duration_days")) : null,
                  instructions: form.get("instructions") || null,
                }],
              }, token);
              formElement.reset();
            }, "Prescription issued.");
          }}>
            <div className="form-grid">
              <label>Medicine<input name="medicine_name" maxLength="150" required /></label>
              <label>Strength<input name="strength" maxLength="50" /></label>
              <label>Dosage<input name="dosage" maxLength="50" required /></label>
              <label>Duration (days)<input name="duration_days" type="number" min="1" /></label>
            </div>
            <label>Instructions<input name="instructions" maxLength="255" /></label>
            <Button type="submit" loading={loading} disabled={loading}>Issue prescription</Button>
          </form>
        </Card>}
      </>;
    }
    if (page === "profile") {
      return data.profile ? (
        <DoctorProfilePage
          token={token}
          profile={data.profile}
          onUpdated={(profile) => changeData("profile", profile)}
        />
      ) : <Empty message="Profile not found." />;
    }
    if (page === "notif") {
      return data.notifications.length ? (
        <Card>
          <div className="row card-heading"><h3>Notifications</h3></div>
          {data.notifications.map((item) => (
            <div className="row" key={item.id}>
              <span>
                <b>{item.title}</b><br />{item.message}<br />
                <small>{new Date(item.created_at).toLocaleString()}</small>
              </span>
              {item.is_read ? <Status>read</Status> : <Button size="small" variant="ghost" onClick={() => markRead(item.id)}>Mark read</Button>}
            </div>
          ))}
        </Card>
      ) : <Empty message="No notifications." />;
    }
    return <Empty />;
  };

  const renderAdminPage = () => {
    if (page === "stats") {
      const stats = data.stats;
      const appointmentTotal = stats?.appointments_by_status.reduce((total, item) => total + item.count, 0) || 0;
      const cancelledAppointments = stats?.appointments_by_status
        .filter((item) => ["cancelled", "canceled"].includes(item.status.toLowerCase()))
        .reduce((total, item) => total + item.count, 0) || 0;
      return <>
        <div className="analytics-toolbar">
          <div><h3>Clinic dashboard</h3><p className="muted">Performance and demand for the selected period.</p></div>
          <AnalyticsPeriod value={analyticsDays} onChange={setAnalyticsDays} />
        </div>
        {stats ? <>
          <div className="metrics">
            <Metric value={stats.visits_per_week.reduce((total, item) => total + item.count, 0)} label={`Completed visits · ${analyticsDays} days`} />
            <Metric value={money(stats.revenue)} label={`Paid revenue · ${analyticsDays} days`} />
            <Metric value={stats.new_patients} label={`New patients · ${analyticsDays} days`} />
            <Metric value={stats.doctor_load.reduce((total, item) => total + item.appointments, 0)} label={`Appointments · next ${analyticsDays} days`} />
            <Metric value={appointmentTotal ? `${Math.round((cancelledAppointments / appointmentTotal) * 100)}%` : "0%"} label="Cancelled bookings · selected period" />
          </div>
          <div className="two-col">
            <AnalyticsBarChart
              title="Completed visits by week"
              items={stats.visits_per_week}
              label={(item) => displayDate(item.week_start)}
              series={[{ key: "count", name: "Visits", color: "teal" }]}
            />
            <AnalyticsBarChart
              title={`Doctor appointments · next ${analyticsDays} days`}
              items={stats.doctor_load.map((item) => ({ ...item, key: item.doctor_id, count: item.appointments }))}
              label={(item) => item.doctor_name}
              series={[{ key: "count", name: "Appointments", color: "green" }]}
            />
            <AnalyticsBarChart
              title="Paid revenue by week"
              items={stats.revenue_per_week}
              label={(item) => displayDate(item.week_start)}
              series={[{ key: "amount", name: "Revenue", color: "teal" }]}
            />
            <AnalyticsBarChart
              title="New patient registrations"
              items={stats.new_patients_per_week}
              label={(item) => displayDate(item.week_start)}
              series={[{ key: "count", name: "Patients", color: "green" }]}
            />
            <AnalyticsBarChart
              title="Appointments by status"
              items={stats.appointments_by_status.map((item) => ({ ...item, key: item.status }))}
              label={(item) => displayStatus(item.status)}
              series={[{ key: "count", name: "Appointments", color: "teal" }]}
            />
          </div>
        </> : <Empty message={loading ? "Loading analytics…" : "Analytics are unavailable."} />}
      </>;
    }

    if (page === "patients") return <Card><h3>Patients</h3>
      <Table columns={["Name", "Phone", "Email", "Date of birth", "Active"]} rows={data.patients.map((item) => ({
        key: item.id,
        cells: [item.full_name, item.phone, item.email || "—", displayDate(item.date_of_birth), item.is_active ? "Yes" : "No"],
      }))} />
    </Card>;

    if (page === "staff") return <>
      <Card>
        <div className="row card-heading"><h3>Doctors</h3><span className="muted">Click a doctor or Edit to change their profile.</span></div>
        <Table columns={["Photo", "Name", "Specialty", "Email", "Fee", "Active", "Action"]} rows={data.doctors.map((item) => ({
          key: item.id,
          cells: [
            item.profile_picture ? <img className="avatar" src={mediaUrl(item.profile_picture)} alt="" style={{ width: 36, height: 36, objectFit: "cover", borderRadius: "50%" }} /> : <span className="avatar" style={{ width: 36, height: 36, fontSize: 16 }}>{item.full_name?.charAt(0).toUpperCase()}</span>,
            <Button size="small" variant="ghost" onClick={() => setEditingDoctor(item)}>{item.full_name}</Button>,
            item.specialty,
            item.email || "—",
            money(item.consultation_fee),
            item.is_active ? "Yes" : "No",
            <Button size="small" onClick={() => setEditingDoctor(item)}>Edit</Button>,
          ],
        }))} />
      </Card>
      <Card><h3>Staff</h3><Table columns={["Name", "Role", "Email", "Phone", "Active"]} rows={data.staff.map((item) => ({
        key: item.id,
        cells: [item.full_name, item.staff_role, item.email || "—", item.phone || "—", item.is_active ? "Yes" : "No"],
      }))} /></Card>
      {editingDoctor && <Card>
        <div className="row card-heading">
          <h3>Edit {editingDoctor.full_name}</h3>
          <Button variant="ghost" size="small" onClick={() => setEditingDoctor(null)}>Close</Button>
        </div>
        {editingDoctor.profile_picture && <img className="avatar" src={mediaUrl(editingDoctor.profile_picture)} alt="" style={{ width: 64, height: 64, objectFit: "cover", borderRadius: "50%" }} />}
        <form className="form-grid" onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          const payload = {
            full_name: form.get("full_name"),
            email: form.get("email"),
            phone: form.get("phone") || null,
            specialty: form.get("specialty"),
            qualification: form.get("qualification") || null,
            opening_hours: form.get("opening_hours") || null,
            experience_years: form.get("experience_years") ? Number(form.get("experience_years")) : null,
            consultation_fee: form.get("consultation_fee"),
            room_no: form.get("room_no") || null,
            is_active: form.get("is_active") === "on",
          };
          runAction(async () => {
            const updated = await api("put", `/admin/doctors/${editingDoctor.id}`, payload, token);
            setEditingDoctor(null);
            changeData("doctors", data.doctors.map((doctor) => doctor.id === updated.id ? updated : doctor));
          }, "Doctor updated. The doctor will be notified.");
        }}>
          <label>Full name<input name="full_name" required defaultValue={editingDoctor.full_name} /></label>
          <label>Email<input name="email" type="email" required defaultValue={editingDoctor.email || ""} /></label>
          <label>Phone<input name="phone" defaultValue={editingDoctor.phone || ""} /></label>
          <label>Specialty<input name="specialty" required defaultValue={editingDoctor.specialty} /></label>
          <label>Qualification<input name="qualification" defaultValue={editingDoctor.qualification || ""} /></label>
          <label>Working hours<input name="opening_hours" defaultValue={editingDoctor.opening_hours || ""} placeholder="9:00 AM - 6:00 PM" /></label>
          <label>Experience (years)<input name="experience_years" type="number" min="0" defaultValue={editingDoctor.experience_years ?? ""} /></label>
          <label>Consultation fee<input name="consultation_fee" required defaultValue={String(editingDoctor.consultation_fee)} /></label>
          <label>Room number<input name="room_no" defaultValue={editingDoctor.room_no || ""} /></label>
          <label className="checkbox-label"><input type="checkbox" name="is_active" defaultChecked={editingDoctor.is_active} /> Active account</label>
          <Button type="submit" loading={loading} disabled={loading}>Save changes</Button>
        </form>
      </Card>}
    </>;

    if (page === "sched") return <ScheduleManager
      token={token}
      doctors={data.doctors}
      loading={loading}
      notify={notify}
      runAction={runAction}
    />;

    if (page === "appts") return <Card><h3>Appointments</h3>
      <Table columns={["Date and time", "Patient", "Doctor", "Status", "Action"]} rows={data.appointments.map((item) => ({
        key: item.id,
        cells: [
          `${displayDate(item.appointment_date)} ${displayTime(item.start_time)}`,
          data.patients.find((patient) => patient.id === item.patient_id)?.full_name || `Patient #${item.patient_id}`,
          data.doctors.find((doctor) => doctor.id === item.doctor_id)?.full_name || `Doctor #${item.doctor_id}`,
          <Status key="status">{item.status}</Status>,
          item.status === "confirmed" ? <Button key="checkin" size="small" onClick={() => runAction(
            () => api("post", `/admin/appointments/${item.id}/check-in`, {}, token),
            "Patient checked in.",
          )}>Check in</Button> : "—",
        ],
      }))} />
    </Card>;

    if (page === "bill" && data.billing) return <>
      <div className="metrics">
        <Metric value={data.billing.invoice_count} label="Invoices" />
        <Metric value={money(data.billing.total_invoiced)} label="Total invoiced" />
        <Metric value={money(data.billing.paid_total)} label="Paid" />
        <Metric value={money(data.billing.due_total)} label="Due" />
      </div>
    </>;

    if (page === "settings" && data.settings) return <Card><h3>Clinic settings</h3>
      <form onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const payload = {
          clinic_name: form.get("clinic_name"),
          address: form.get("address") || null,
          phone: form.get("phone") || null,
          opening_time: form.get("opening_time"),
          closing_time: form.get("closing_time"),
          default_slot_minutes: Number(form.get("default_slot_minutes")),
          reminders_enabled: form.get("reminders_enabled") === "on",
          walkin_enabled: form.get("walkin_enabled") === "on",
        };
        runAction(async () => changeData("settings", await api("put", "/admin/clinic-settings", payload, token)), "Settings saved.");
      }}>
        <div className="form-grid">
          <label>Clinic name<input name="clinic_name" required defaultValue={data.settings.clinic_name} /></label>
          <label>Phone<input name="phone" defaultValue={data.settings.phone || ""} /></label>
          <label>Opening time<input name="opening_time" type="time" required defaultValue={displayTime(data.settings.opening_time)} /></label>
          <label>Closing time<input name="closing_time" type="time" required defaultValue={displayTime(data.settings.closing_time)} /></label>
          <label>Default slot duration (minutes)<input name="default_slot_minutes" type="number" min="1" max="240" required defaultValue={data.settings.default_slot_minutes} /></label>
        </div>
        <label>Address<textarea name="address" rows="3" defaultValue={data.settings.address || ""} /></label>
        <label className="checkbox-label"><input name="reminders_enabled" type="checkbox" defaultChecked={data.settings.reminders_enabled} /> Reminders enabled</label>
        <label className="checkbox-label"><input name="walkin_enabled" type="checkbox" defaultChecked={data.settings.walkin_enabled} /> Walk-ins enabled</label>
        <Button type="submit" loading={loading} disabled={loading}>Save settings</Button>
      </form>
    </Card>;
    return <Empty message="No data available." />;
  };

  const renderPharmacyPage = () => {
    if (page === "dashboard") {
      const analytics = data.pharmacyAnalytics;
      return <>
        <div className="analytics-toolbar">
          <div><h3>Pharmacy analytics</h3><p className="muted">Current queue and dispensing activity for the selected period.</p></div>
          <AnalyticsPeriod value={analyticsDays} onChange={setAnalyticsDays} />
        </div>
        {analytics ? <>
          <div className="metrics">
            <Metric value={analytics.pending} label="Pending prescriptions · all open" />
            <Metric value={analytics.preparing} label="Preparing · all open" />
            <Metric value={analytics.dispensed} label={`Dispensed · ${analyticsDays} days`} />
          </div>
          <div className="two-col">
            <AnalyticsBarChart
              title="Prescription activity by week"
              items={analytics.prescriptions_per_week}
              label={(item) => displayDate(item.week_start)}
              series={[
                { key: "created", name: "Issued", color: "green" },
                { key: "dispensed", name: "Dispensed", color: "teal" },
              ]}
            />
            <AnalyticsBarChart
              title="Most dispensed medicines"
              items={analytics.top_medicines.map((item) => ({ ...item, key: item.medicine_name, count: item.count }))}
              label={(item) => item.medicine_name}
              series={[{ key: "count", name: "Dispensed", color: "teal" }]}
            />
          </div>
        </> : <Empty message={loading ? "Loading pharmacy analytics…" : "Analytics are unavailable."} />}
      </>;
    }

    return <>
    <Card>
      <div className="row card-heading">
        <h3>{page === "search" ? "Dispensed prescriptions" : "Prescription queue"}</h3>
        <input className="search-input" type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search patient, medicine, or diagnosis" />
      </div>
      {data.prescriptions.length ? data.prescriptions.map((group) => (
        <Card key={group.consultation_id}>
          <h3>{group.patient_name} · {group.patient_phone || "No phone"}</h3>
          <p className="muted">{displayDate(group.appointment_date)} {displayTime(group.start_time)} · {group.doctor_name}</p>
          <Table columns={["Medicine", "Strength", "Dosage", "Duration", "Instructions", "Status", "Update"]} rows={group.medicines.map((item) => ({
            key: item.prescription_id,
            cells: [
              item.medicine_name,
              item.strength || "—",
              item.dosage,
              item.duration_days ? `${item.duration_days} days` : "—",
              item.instructions || "—",
              <Status key="status">{item.status}</Status>,
              item.status !== "dispensed" ? <select key="update" aria-label={`Update ${item.medicine_name}`} value={item.status} onChange={(event) => runAction(
                () => api("patch", `/pharmacy/prescriptions/${item.prescription_id}/status`, { status: event.target.value }, token),
                "Prescription status updated.",
              )}>
                <option value="pending">Pending</option>
                <option value="preparing">Preparing</option>
                <option value="dispensed">Dispensed</option>
              </select> : "—",
            ],
          }))} />
        </Card>
      )) : <p className="muted">No prescriptions found.</p>}
    </Card>
  </>;
  };

  if (route.startsWith("feedback?")) {
    const token = new URLSearchParams(route.slice("feedback?".length)).get("token") || "";
    return <FeedbackPage token={token} />;
  }
  if (portal === "login" || portal === "signup") return <>{renderLogin()}<div className={`toast${toast ? " visible" : ""}`} role="status">{toast}</div></>;
  if (!role || !token) return <>{renderHome()}<div className={`toast${toast ? " visible" : ""}`} role="status">{toast}</div></>;
  if (!user || user.role !== (role.authRole || role.key)) return <div className="login-page"><p className="muted">Loading account…</p></div>;

  const activePage = role.nav.some(([key]) => key === page) ? page : role.nav[0][0];
  const PageIcon = ICONS[activePage] || ClipboardList;
  const pageTitle = role.nav.find(([key]) => key === activePage)[1];
  const unreadCount = data.notifications.filter((item) => !item.is_read).length;
  const renderPage = role.key === "patient"
    ? renderPatientPage
    : role.key === "doctor"
      ? renderDoctorPage
      : role.key === "admin"
        ? renderAdminPage
        : renderPharmacyPage;

  return (
    <div className="dashboard">
      <aside className="sidebar">
        <Logo />
        <nav>{role.nav.map(([key, label]) => {
          const NavIcon = ICONS[key] || ClipboardList;
          return <a className={key === activePage ? "active" : ""} href={`#${portal}-${key}`} key={key}><NavIcon size={17} />{label}</a>;
        })}</nav>
        <Button className="sign-out" onClick={logout}><LogOut size={17} />Sign out</Button>
      </aside>
      <section className="dashboard-main">
        <header className="topbar">
          <h2><PageIcon size={21} />{pageTitle}</h2>
          <div className="topbar-actions">
            {loading && <span className="muted">Loading…</span>}
            {role.key === "patient" && <Button className="icon-button" aria-label={`Notifications, ${unreadCount} unread`} onClick={() => { window.location.hash = "patient-notif"; }}><Bell size={18} /></Button>}
            <i className="avatar" title={user.full_name}>{user.full_name.charAt(0).toUpperCase()}</i>
          </div>
        </header>
        <main className="page-content">{renderPage()}</main>
      </section>
      <div className={`toast${toast ? " visible" : ""}`} role="status">{toast}</div>
    </div>
  );
}

function ScheduleManager({ token, doctors, loading, notify, runAction }) {
  const [doctorId, setDoctorId] = useState("");
  const [schedules, setSchedules] = useState([]);
  const [leaves, setLeaves] = useState([]);

  useEffect(() => {
    if (!doctorId) {
      setSchedules([]);
      setLeaves([]);
      return;
    }
    Promise.all([
      api("get", `/admin/doctors/${doctorId}/schedules`, undefined, token),
      api("get", `/admin/doctors/${doctorId}/leaves`, undefined, token),
    ]).then(([nextSchedules, nextLeaves]) => {
      setSchedules(nextSchedules);
      setLeaves(nextLeaves);
    }).catch((error) => notify(apiError(error)));
  }, [doctorId, token, notify]);

  const saveSchedules = async (nextSchedules) => {
    const saved = await api("put", `/admin/doctors/${doctorId}/schedules`, {
      schedules: nextSchedules.map(({ weekday, start_time, end_time, slot_minutes, is_active }) => ({
        weekday,
        start_time,
        end_time,
        slot_minutes,
        is_active,
      })),
    }, token);
    setSchedules(saved);
  };

  return <>
    <Card><h3>Weekly schedule</h3>
      <label>Doctor<select value={doctorId} onChange={(event) => setDoctorId(event.target.value)}>
        <option value="">Select a doctor</option>
        {doctors.map((doctor) => <option key={doctor.id} value={doctor.id}>{doctor.full_name}</option>)}
      </select></label>
      {doctorId && <>
        <Table columns={["Weekday", "Start", "End", "Slot minutes", "Action"]} rows={schedules.map((item) => ({
          key: item.id,
          cells: [
            ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][item.weekday],
            displayTime(item.start_time),
            displayTime(item.end_time),
            item.slot_minutes,
            <Button key="remove" size="small" variant="ghost" onClick={() => runAction(async () => {
              const next = schedules.filter((schedule) => schedule.id !== item.id);
              await saveSchedules(next);
            }, "Schedule updated.")}>Remove</Button>,
          ],
        }))} />
        <form className="form-grid" onSubmit={(event) => {
          event.preventDefault();
          const formElement = event.currentTarget;
          const form = new FormData(event.currentTarget);
          const schedule = {
            weekday: Number(form.get("weekday")),
            start_time: form.get("start_time"),
            end_time: form.get("end_time"),
            slot_minutes: Number(form.get("slot_minutes")),
            is_active: true,
          };
          runAction(async () => {
            await saveSchedules([...schedules, schedule]);
            formElement.reset();
          }, "Schedule saved.");
        }}>
          <label>Weekday<select name="weekday">{["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((day, index) => <option value={index} key={day}>{day}</option>)}</select></label>
          <label>Start<input name="start_time" type="time" required /></label>
          <label>End<input name="end_time" type="time" required /></label>
          <label>Slot minutes<input name="slot_minutes" type="number" min="1" max="240" required /></label>
          <Button type="submit" loading={loading} disabled={loading}>Add schedule</Button>
        </form>
      </>}
    </Card>
    {doctorId && <Card><h3>Leave dates</h3>
      <Table columns={["Date", "Reason", "Action"]} rows={leaves.map((item) => ({
        key: item.id,
        cells: [
          displayDate(item.leave_date),
          item.reason || "—",
          <Button key="delete" size="small" variant="ghost" onClick={() => runAction(async () => {
            await api("delete", `/admin/doctors/${doctorId}/leaves/${item.id}`, undefined, token);
            setLeaves((current) => current.filter((leave) => leave.id !== item.id));
          }, "Leave removed.")}>Remove</Button>,
        ],
      }))} />
      <form className="form-grid" onSubmit={(event) => {
        event.preventDefault();
        const formElement = event.currentTarget;
        const form = new FormData(event.currentTarget);
        runAction(async () => {
          const leave = await api("post", `/admin/doctors/${doctorId}/leaves`, {
            leave_date: form.get("leave_date"),
            reason: form.get("reason") || null,
          }, token);
          setLeaves((current) => [...current, leave]);
          formElement.reset();
        }, "Leave date added.");
      }}>
        <label>Date<input type="date" name="leave_date" min={localDate()} required /></label>
        <label>Reason<input name="reason" maxLength="255" /></label>
        <Button type="submit" loading={loading} disabled={loading}>Add leave</Button>
      </form>
    </Card>}
  </>;
}

export default App;
