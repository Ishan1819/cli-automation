import AppLayout from "../layouts/AppLayout";
import {
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Clock3,
  FileText,
  HeartPulse,
  MessageCircle,
  Stethoscope,
  UsersRound,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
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

const patientNavItems = [
  { id: "home", label: "Home" },
  { id: "booking", label: "Book appointment" },
  { id: "portal", label: "Patient portal" },
  { id: "queue", label: "Live queue" },
  { id: "assistant", label: "AI assistant" },
];

const serviceCards = [
  { icon: CalendarDays, title: "Appointments", description: "Choose a doctor and an available time.", section: "booking" },
  { icon: FileText, title: "Care records", description: "Review visit history, prescriptions and reports.", section: "portal" },
  { icon: Clock3, title: "Live queue", description: "Check today's token and estimated place.", section: "queue" },
  { icon: MessageCircle, title: "Clinic assistant", description: "Get help with booking and clinic questions.", section: "assistant" },
];

const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function dateInputValue(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function getCalendarCells(month) {
  const firstDay = new Date(month.getFullYear(), month.getMonth(), 1);
  const startOffset = (firstDay.getDay() + 6) % 7;
  return Array.from({ length: 42 }, (_, index) => {
    const date = new Date(month.getFullYear(), month.getMonth(), index - startOffset + 1);
    return { date, value: dateInputValue(date), inMonth: date.getMonth() === month.getMonth() };
  });
}

function formatClock(value) {
  return new Date(value).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function formatDate(value, options = { weekday: "long", month: "long", day: "numeric", year: "numeric" }) {
  return new Date(`${value.slice(0, 10)}T00:00:00`).toLocaleDateString([], options);
}

function PatientConsole() {
  const { user } = useAuth();
  const [activeSection, setActiveSection] = useState("home");
  const [appointments, setAppointments] = useState([]);
  const [visits, setVisits] = useState([]);
  const [doctors, setDoctors] = useState([]);
  const [doctorId, setDoctorId] = useState("");
  const [selectedDate, setSelectedDate] = useState(() => dateInputValue(new Date()));
  const [calendarMonth, setCalendarMonth] = useState(() => {
    const today = new Date();
    return new Date(today.getFullYear(), today.getMonth(), 1);
  });
  const [slots, setSlots] = useState([]);
  const [selectedSlot, setSelectedSlot] = useState("");
  const [slotDuration, setSlotDuration] = useState(15);
  const [availabilityLoading, setAvailabilityLoading] = useState(false);
  const [availabilityError, setAvailabilityError] = useState("");
  const [availabilityVersion, setAvailabilityVersion] = useState(0);
  const [bookingReason, setBookingReason] = useState("");
  const [bookingError, setBookingError] = useState("");
  const [bookingNotice, setBookingNotice] = useState("");
  const [pageError, setPageError] = useState("");
  const [queue, setQueue] = useState({ entries: [] });
  const [queueError, setQueueError] = useState("");
  const [queueLoading, setQueueLoading] = useState(false);
  const [queueNotice, setQueueNotice] = useState("");
  const [waitlistOffers, setWaitlistOffers] = useState([]);
  const [waitlists, setWaitlists] = useState([]);
  const [reminders, setReminders] = useState([]);
  const [chatMessages, setChatMessages] = useState([]);
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const todayValue = dateInputValue(new Date());

  const refreshPatientData = useCallback(async () => {
    const [appointmentsResponse, visitsResponse] = await Promise.all([
      api.get("/appointments/"),
      api.get("/visits/my"),
    ]);
    setAppointments(appointmentsResponse.data);
    setVisits(visitsResponse.data);
  }, []);

  const refreshOffers = useCallback(async () => {
    const { data } = await api.get("/waitlist/offers");
    setWaitlistOffers(data);
  }, []);

  const loadWaitlists = useCallback(async () => {
    const { data } = await api.get("/waitlist/my");
    setWaitlists(data);
  }, []);

  const loadQueue = useCallback(async () => {
    setQueueLoading(true);
    try {
      const { data } = await api.get("/appointments/queue");
      setQueue(data);
      setQueueError("");
    } catch (error) {
      setQueueError(error.response?.data?.detail || "Unable to load your live queue.");
    } finally {
      setQueueLoading(false);
    }
  }, []);

  useEffect(() => {
    if (user?.role !== "patient") return undefined;
    refreshPatientData().catch((error) => {
      setPageError(error.response?.data?.detail || "Unable to load your patient information.");
    });
    api.get("/doctors/")
      .then(({ data }) => {
        setDoctors(data);
        setDoctorId((current) => current || String(data[0]?.id || ""));
      })
      .catch((error) => setPageError(error.response?.data?.detail || "Unable to load the clinic's doctors."));
    refreshOffers().catch((error) => setQueueError(error.response?.data?.detail || "Unable to load waitlist offers."));
    loadWaitlists().catch((error) => setQueueError(error.response?.data?.detail || "Unable to load your waitlist."));
    api.get("/reminders/my")
      .then(({ data }) => setReminders(data))
      .catch((error) => setPageError(error.response?.data?.detail || "Unable to load reminders."));
    api.get("/chat/history")
      .then(({ data }) => setChatMessages(data))
      .catch((error) => setPageError(error.response?.data?.detail || "Unable to load assistant history."));
    return undefined;
  }, [user?.id, user?.role, refreshPatientData, refreshOffers, loadWaitlists]);

  useEffect(() => {
    if (user?.role !== "patient" || !doctorId || !selectedDate) return undefined;
    let active = true;
    setAvailabilityLoading(true);
    setAvailabilityError("");
    setSlots([]);
    setSelectedSlot("");
    api.get("/appointments/availability", {
      params: { doctor_id: Number(doctorId), date: selectedDate },
    })
      .then(({ data }) => {
        if (!active) return;
        setSlots(data.slots);
        setSlotDuration(data.duration_minutes);
      })
      .catch((error) => {
        if (active) setAvailabilityError(error.response?.data?.detail || "Unable to load available time slots.");
      })
      .finally(() => {
        if (active) setAvailabilityLoading(false);
      });
    return () => { active = false; };
  }, [user?.role, doctorId, selectedDate, availabilityVersion]);

  useEffect(() => {
    if (activeSection !== "booking" || user?.role !== "patient" || !doctorId || !selectedDate) return undefined;
    const intervalId = window.setInterval(() => {
      api.get("/appointments/availability", {
        params: { doctor_id: Number(doctorId), date: selectedDate },
      })
        .then(({ data }) => setSlots(data.slots))
        .catch((error) => setAvailabilityError(error.response?.data?.detail || "Unable to refresh available times."));
    }, 15000);
    return () => window.clearInterval(intervalId);
  }, [activeSection, user?.role, doctorId, selectedDate]);

  useEffect(() => {
    if (activeSection !== "queue" || user?.role !== "patient") return undefined;
    loadQueue();
    loadWaitlists().catch((error) => setQueueError(error.response?.data?.detail || "Unable to refresh your waitlist."));
    const intervalId = window.setInterval(() => {
      loadQueue();
      loadWaitlists().catch((error) => setQueueError(error.response?.data?.detail || "Unable to refresh your waitlist."));
    }, 30000);
    return () => window.clearInterval(intervalId);
  }, [activeSection, user?.role, loadQueue, loadWaitlists]);

  const bookAppointment = async (event) => {
    event.preventDefault();
    setBookingError("");
    setBookingNotice("");
    const chosenSlot = slots.find((slot) => slot.start === selectedSlot && slot.available);
    if (!chosenSlot) {
      setBookingError("Choose an available time before continuing.");
      return;
    }
    try {
      const { data } = await api.post("/appointments/", {
        patient_id: 0,
        doctor_id: Number(doctorId),
        scheduled_start: chosenSlot.start,
        duration_minutes: slotDuration,
        reason: bookingReason.trim() || undefined,
      });
      setBookingNotice(data.confirmation_email_status === "sent"
        ? "Your appointment is confirmed. A confirmation email has been sent."
        : "Your appointment is confirmed, but the email could not be sent yet. Please contact the clinic if it does not arrive.");
      setBookingReason("");
      setSelectedSlot("");
      setAvailabilityVersion((version) => version + 1);
      await refreshPatientData();
    } catch (error) {
      setBookingError(error.response?.data?.detail || "Unable to book this appointment. Please choose another time.");
    }
  };

  const cancelAppointment = async (appointmentId) => {
    setPageError("");
    const reason = window.prompt("Why are you cancelling this appointment?");
    if (reason === null) return;
    try {
      await api.post(`/appointments/${appointmentId}/cancel`, { reason });
      await refreshPatientData();
      setAvailabilityVersion((version) => version + 1);
    } catch (error) {
      setPageError(error.response?.data?.detail || "Unable to cancel this appointment.");
    }
  };

  const joinWaitlist = async () => {
    setQueueError("");
    setQueueNotice("");
    if (!doctorId) {
      setQueueError("Choose a doctor in Appointments before joining the waitlist.");
      return;
    }
    try {
      await api.post("/waitlist/join", {
        doctor_id: Number(doctorId),
        duration_minutes: 15,
      });
      setQueueNotice("You have joined the waitlist.");
      await Promise.all([loadWaitlists(), refreshOffers()]);
    } catch (error) {
      setQueueError(error.response?.data?.detail || "Unable to join the waitlist.");
    }
  };

  const hasBookedAppointmentWithSelectedDoctor = appointments.some((appointment) => (
    Number(appointment.doctor_id) === Number(doctorId)
    && ["scheduled", "confirmed"].includes(appointment.status)
    && new Date(appointment.scheduled_end) > new Date()
  ));

  const respondToOffer = async (offerId, action) => {
    setQueueError("");
    try {
      await api.post(`/waitlist/offers/${offerId}/${action}`);
      await Promise.all([refreshOffers(), refreshPatientData(), loadQueue(), loadWaitlists()]);
    } catch (error) {
      setQueueError(error.response?.data?.detail || "Unable to update this waitlist offer.");
    }
  };

  const sendChat = async (event) => {
    event.preventDefault();
    const message = chatInput.trim();
    if (!message) return;
    setChatMessages((items) => [...items, { role: "patient", content: message }]);
    setChatInput("");
    setChatLoading(true);
    try {
      const { data } = await api.post("/chat/", { message });
      setChatMessages((items) => [...items, { role: "assistant", content: data.reply }]);
    } catch (error) {
      setChatMessages((items) => [...items, { role: "assistant", content: "The clinic assistant is unavailable right now." }]);
    } finally {
      setChatLoading(false);
    }
  };

  const calendarCells = getCalendarCells(calendarMonth);
  const upcomingAppointments = appointments
    .filter((appointment) => ["scheduled", "confirmed"].includes(appointment.status) && new Date(appointment.scheduled_start) >= new Date())
    .sort((a, b) => new Date(a.scheduled_start) - new Date(b.scheduled_start));
  const prescriptions = visits.filter((visit) => visit.prescriptions);
  const reports = visits.filter((visit) => visit.diagnoses || visit.symptoms || visit.follow_up_instructions || visit.consultation_notes);

  return (
    <AppLayout
      title="Patient portal"
      navItems={patientNavItems}
      activeSection={activeSection}
      onNavigate={setActiveSection}
    >
      <div className="patient-console-page">
        {pageError && <p className="console-error" role="alert">{pageError}</p>}

        {activeSection === "home" && (
          <section className="console-section">
            <div className="console-welcome-card">
              <div>
                <p className="console-eyebrow">YOUR CARE, CONNECTED</p>
                <h2>Welcome back, {user?.full_name?.split(" ")[0] || "there"}.</h2>
                <p>Book a visit, review your health records, and stay up to date with your clinic.</p>
              </div>
              <button type="button" className="console-primary-button" onClick={() => setActiveSection("booking")}>
                Book an appointment <CalendarDays size={16} />
              </button>
            </div>

            <div className="console-clinic-strip">
              <div className="console-clinic-mark"><HeartPulse size={22} /></div>
              <div className="console-clinic-copy">
                <span>YOUR CLINIC</span>
                <h3>Aetheris Health</h3>
                <p>Patient appointments, clinical records, and follow-up support in one place.</p>
              </div>
              <div className="console-clinic-hours">
                <Clock3 size={17} />
                <div><span>BOOKING HOURS</span><strong>08:00 – 18:00</strong></div>
              </div>
            </div>

            <div className="console-section-heading">
              <div><p className="console-eyebrow">PATIENT SERVICES</p><h2>What would you like to do?</h2></div>
            </div>
            <div className="console-service-grid">
              {serviceCards.map(({ icon: Icon, title, description, section }) => (
                <button type="button" className="console-service-card" key={section} onClick={() => setActiveSection(section)}>
                  <span className="console-service-icon"><Icon size={20} /></span>
                  <strong>{title}</strong>
                  <span>{description}</span>
                  <span className="console-service-link">Open section <ChevronRight size={14} /></span>
                </button>
              ))}
            </div>

            <div className="console-section-heading console-doctors-heading">
              <div><p className="console-eyebrow">YOUR CARE TEAM</p><h2>Meet the doctors</h2></div>
              <button type="button" className="console-text-button" onClick={() => setActiveSection("booking")}>Find a time <ChevronRight size={15} /></button>
            </div>
            {doctors.length === 0 ? (
              <div className="console-empty-state">Doctor profiles will appear here when the clinic adds them.</div>
            ) : (
              <div className="console-doctor-grid">
                {doctors.map((doctor) => (
                  <article className="console-doctor-card" key={doctor.id}>
                    <span className="console-doctor-avatar"><Stethoscope size={19} /></span>
                    <div><h3>{doctor.full_name}</h3><p>{doctor.specialty || "Specialty not listed"}</p></div>
                    <button
                      type="button"
                      aria-label={`Book with ${doctor.full_name}`}
                      onClick={() => { setDoctorId(String(doctor.id)); setActiveSection("booking"); }}
                    >
                      <ChevronRight size={17} />
                    </button>
                  </article>
                ))}
              </div>
            )}
          </section>
        )}

        {activeSection === "booking" && (
          <section className="console-section">
            <div className="console-page-heading">
              <p className="console-eyebrow">BOOK A VISIT</p>
              <h2>Choose a time that works for you.</h2>
              <p>Select your doctor, date, and an available 15-minute start time.</p>
            </div>
            <div className="console-booking-layout">
              <section className="console-calendar-card" aria-label="Appointment calendar">
                <div className="console-calendar-toolbar">
                  <div className="console-calendar-caption"><CalendarDays size={18} /><span>Appointment calendar</span></div>
                  <div className="console-month-picker">
                    <button type="button" aria-label="Previous month" onClick={() => setCalendarMonth((month) => new Date(month.getFullYear(), month.getMonth() - 1, 1))}>
                      <ChevronLeft size={17} />
                    </button>
                    <strong>{calendarMonth.toLocaleDateString([], { month: "long", year: "numeric" })}</strong>
                    <button type="button" aria-label="Next month" onClick={() => setCalendarMonth((month) => new Date(month.getFullYear(), month.getMonth() + 1, 1))}>
                      <ChevronRight size={17} />
                    </button>
                  </div>
                </div>
                <div className="console-calendar-grid console-calendar-weekdays">
                  {weekdays.map((day) => <span key={day}>{day}</span>)}
                </div>
                <div className="console-calendar-grid console-calendar-days">
                  {calendarCells.map(({ date, value, inMonth }) => {
                    const isPast = value < todayValue;
                    const isSelected = value === selectedDate;
                    return (
                      <button
                        type="button"
                        key={value}
                        className={`${isSelected ? "is-selected" : ""} ${!inMonth ? "is-outside-month" : ""} ${value === todayValue ? "is-today" : ""}`}
                        disabled={!inMonth || isPast}
                        aria-pressed={isSelected}
                        onClick={() => setSelectedDate(value)}
                      >
                        <span>{date.getDate()}</span>
                        {value === todayValue && <i>Today</i>}
                      </button>
                    );
                  })}
                </div>
                <div className="console-calendar-legend">
                  <span><i className="legend-available" />Available date</span>
                  <span><i className="legend-selected" />Selected date</span>
                </div>
              </section>

              <form className="console-slot-card" onSubmit={bookAppointment}>
                <div className="console-slot-heading">
                  <div>
                    <p className="console-eyebrow">SELECT A SLOT</p>
                    <h3>{formatDate(selectedDate)}</h3>
                  </div>
                  <span className="console-slot-interval"><Clock3 size={13} />15 min intervals</span>
                </div>
                <label className="console-field-label">
                  Doctor
                  <select value={doctorId} onChange={(event) => setDoctorId(event.target.value)} required>
                    <option value="" disabled>Select a doctor</option>
                    {doctors.map((doctor) => (
                      <option key={doctor.id} value={doctor.id}>
                        {doctor.specialty ? `${doctor.full_name} — ${doctor.specialty}` : doctor.full_name}
                      </option>
                    ))}
                  </select>
                </label>
                {availabilityError && <p className="console-error" role="alert">{availabilityError}</p>}
                {availabilityLoading ? (
                  <div className="console-loading-slots">Checking availability…</div>
                ) : slots.length === 0 ? (
                  <div className="console-loading-slots">{doctorId ? "No time slots available for this date." : "Choose a doctor to see available times."}</div>
                ) : (
                  <div className="console-time-slots" aria-label="Available appointment times">
                    {slots.map((slot) => (
                      <span
                        className={`console-slot-tooltip ${slot.available ? "" : "is-unavailable"}`}
                        data-tooltip={slot.available ? "" : slot.waitlist_offer ? "Offered to a waitlist patient" : "Time slot unavailable"}
                        title={slot.available ? undefined : slot.waitlist_offer ? "Offered to a waitlist patient" : "Time slot unavailable"}
                        key={slot.start}
                      >
                        <button
                          type="button"
                          className={`${slot.available ? "is-available" : "is-unavailable"} ${selectedSlot === slot.start ? "is-chosen" : ""}`}
                          disabled={!slot.available}
                          aria-pressed={selectedSlot === slot.start}
                          onClick={() => { setSelectedSlot(slot.start); setBookingError(""); setBookingNotice(""); }}
                        >
                          {formatClock(slot.start)}
                        </button>
                      </span>
                    ))}
                  </div>
                )}
                <label className="console-field-label">
                  Reason for visit <span>(optional)</span>
                  <input value={bookingReason} onChange={(event) => setBookingReason(event.target.value)} placeholder="What would you like help with?" maxLength={2000} />
                </label>
                {selectedSlot && <p className="console-selection-summary">Selected: {formatDate(selectedSlot, { month: "short", day: "numeric" })} at {formatClock(selectedSlot)} · {slotDuration} minutes</p>}
                {bookingError && <p className="console-error" role="alert">{bookingError}</p>}
                {bookingNotice && <p className="console-success" role="status">{bookingNotice}</p>}
                <button type="submit" className="console-primary-button console-book-button" disabled={!doctorId || !selectedSlot || availabilityLoading}>
                  Confirm appointment <ChevronRight size={16} />
                </button>
              </form>
            </div>

            <section className="console-upcoming-panel">
              <div className="console-section-heading">
                <div><p className="console-eyebrow">YOUR SCHEDULE</p><h2>Upcoming appointments</h2></div>
                <button type="button" className="console-text-button" onClick={() => setActiveSection("portal")}>View patient portal <ChevronRight size={15} /></button>
              </div>
              {upcomingAppointments.length === 0 ? (
                <div className="console-empty-state">You have no upcoming appointments yet.</div>
              ) : (
                <div className="console-appointment-list">
                  {upcomingAppointments.slice(0, 4).map((appointment) => (
                    <article className="console-appointment-row" key={appointment.id}>
                      <span className="console-appointment-date"><CalendarDays size={17} /></span>
                      <div><strong>{appointment.doctor_name || "Clinic doctor"}</strong><span>{new Date(appointment.scheduled_start).toLocaleString()}</span></div>
                      <span className="console-status-pill">{appointment.status}</span>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </section>
        )}

        {activeSection === "portal" && (
          <section className="console-section">
            <div className="console-page-heading">
              <p className="console-eyebrow">YOUR PATIENT PORTAL</p>
              <h2>Your health information, together.</h2>
              <p>Review upcoming visits, history, prescriptions, and clinic notes.</p>
            </div>
            <div className="console-portal-stats">
              <article><CalendarDays size={18} /><span>Upcoming appointments</span><strong>{upcomingAppointments.length}</strong></article>
              <article><HeartPulse size={18} /><span>Visit records</span><strong>{visits.length}</strong></article>
              <article><FileText size={18} /><span>Prescriptions</span><strong>{prescriptions.length}</strong></article>
            </div>
            <div className="console-record-grid">
              <section className="console-record-card">
                <div className="console-record-heading"><CalendarDays size={18} /><h3>Upcoming appointments</h3></div>
                {upcomingAppointments.length === 0 ? <p className="console-empty-inline">No upcoming appointments.</p> : (
                  <div className="console-record-list">
                    {upcomingAppointments.map((appointment) => (
                      <article key={appointment.id}>
                        <div><strong>{appointment.doctor_name || "Clinic doctor"}</strong><span>{new Date(appointment.scheduled_start).toLocaleString()}</span></div>
                        {["scheduled", "confirmed"].includes(appointment.status) && <button type="button" onClick={() => cancelAppointment(appointment.id)}>Cancel</button>}
                      </article>
                    ))}
                  </div>
                )}
              </section>
              <section className="console-record-card">
                <div className="console-record-heading"><HeartPulse size={18} /><h3>Visit history</h3></div>
                {visits.length === 0 ? <p className="console-empty-inline">Your visit records will appear here after a clinic visit.</p> : (
                  <div className="console-record-list">
                    {visits.map((visit) => (
                      <article key={visit.id}>
                        <div><strong>{new Date(visit.visit_datetime).toLocaleDateString()}</strong><span>{visit.diagnoses || visit.symptoms || "Clinical visit"}</span></div>
                      </article>
                    ))}
                  </div>
                )}
              </section>
              <section className="console-record-card">
                <div className="console-record-heading"><FileText size={18} /><h3>Prescriptions</h3></div>
                {prescriptions.length === 0 ? <p className="console-empty-inline">No prescriptions are recorded in your visit history.</p> : (
                  <div className="console-record-list">
                    {prescriptions.map((visit) => (
                      <article key={visit.id}>
                        <div><strong>{new Date(visit.visit_datetime).toLocaleDateString()}</strong><span>{visit.prescriptions}</span></div>
                      </article>
                    ))}
                  </div>
                )}
              </section>
              <section className="console-record-card">
                <div className="console-record-heading"><FileText size={18} /><h3>Reports & follow-up</h3></div>
                {reports.length === 0 ? <p className="console-empty-inline">Visit summaries and follow-up notes will appear here when available.</p> : (
                  <div className="console-record-list">
                    {reports.map((visit) => (
                      <article key={visit.id}>
                        <div>
                          <strong>{new Date(visit.visit_datetime).toLocaleDateString()}</strong>
                          <span>{[visit.diagnoses, visit.symptoms, visit.follow_up_instructions, visit.consultation_notes].filter(Boolean).join(" · ")}</span>
                        </div>
                      </article>
                    ))}
                  </div>
                )}
              </section>
            </div>
            <section className="console-record-card console-reminders">
              <div className="console-record-heading"><Clock3 size={18} /><h3>Reminder status</h3></div>
              {reminders.length === 0 ? <p className="console-empty-inline">No reminders are scheduled.</p> : (
                <div className="console-record-list">
                  {reminders.slice(0, 8).map((reminder) => (
                    <article key={reminder.id}>
                      <div><strong>{reminder.reminder_type.replaceAll("_", " ")}</strong><span>{new Date(reminder.scheduled_for).toLocaleString()}</span></div>
                      <span className="console-status-pill">{reminder.status}</span>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </section>
        )}

        {activeSection === "queue" && (
          <section className="console-section">
            <div className="console-page-heading console-queue-title">
              <div><p className="console-eyebrow">TODAY AT THE CLINIC</p><h2>Live queue</h2><p>Your doctor and queue position are shown here.</p></div>
              {!hasBookedAppointmentWithSelectedDoctor
                && !waitlists.some((entry) => entry.doctor_id === Number(doctorId)) && (
                <button
                  type="button"
                  className="console-primary-button"
                  onClick={joinWaitlist}
                  disabled={!doctorId || queueLoading}
                >
                  Add to waitlist <ChevronRight size={15} />
                </button>
              )}
            </div>
            {queueError && <p className="console-error" role="alert">{queueError}</p>}
            {queueNotice && <p className="console-success" role="status">{queueNotice}</p>}
            <p className="console-card-description">
              Waitlist doctor: {doctors.find((doctor) => String(doctor.id) === String(doctorId))?.full_name || "Choose a doctor in Appointments"}.
            </p>
            {hasBookedAppointmentWithSelectedDoctor && (
              <p className="console-empty-inline">You already have a booked appointment with this doctor, so you are not on this waitlist.</p>
            )}
            {waitlists.length > 0 && (
              <div className="console-waitlist-tiles">
                {waitlists.map((entry) => (
                  <article className="console-queue-card" key={entry.id}>
                    <p className="console-eyebrow">DOCTOR WAITLIST</p>
                    <strong className="console-doctor-name">{entry.doctor_name}</strong>
                    <p className="console-waitlist-number">Queue number <strong>#{entry.queue_number}</strong></p>
                    <span className="console-queue-status">
                      {entry.status === "offer_sent" ? "Appointment offered" : `${entry.queue_size} in queue`}
                    </span>
                  </article>
                ))}
              </div>
            )}
            {queueLoading && queue.entries.length === 0 ? (
              <div className="console-empty-state">Checking today's appointments…</div>
            ) : queue.entries.length === 0 ? (
              <div className="console-queue-empty">
                <span><UsersRound size={23} /></span>
                <h3>No appointment in today's queue</h3>
                <p>When you have an appointment scheduled for today, your doctor and queue position will appear here.</p>
              </div>
            ) : (
              <div className="console-queue-grid">
                {queue.entries.map((entry) => (
                  <article className="console-queue-card" key={entry.appointment_id}>
                    <div className="console-queue-card-top"><span>TODAY'S APPOINTMENT</span><span className={`console-queue-status status-${entry.status}`}>{entry.status.replaceAll("_", " ")}</span></div>
                    <strong className="console-doctor-name">{entry.doctor_name}</strong>
                    <p className="console-queue-doctor">Appointment token #{String(entry.token_number).padStart(2, "0")}</p>
                    <div className="console-queue-metrics">
                      <div><span>Your place</span><strong>#{entry.position}</strong></div>
                      <div><span>Estimated wait</span><strong>{entry.estimated_wait_minutes ? `${entry.estimated_wait_minutes} min` : "Now"}</strong></div>
                    </div>
                    <p className="console-queue-time">{new Date(entry.scheduled_start).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</p>
                  </article>
                ))}
              </div>
            )}
            <p className="console-queue-disclaimer">Queue estimates refresh every 30 seconds and may change as appointments progress. For in-clinic check-in, please follow reception's instructions.</p>

            <div className="console-waitlist-grid">
              <section className="console-record-card">
                <div className="console-record-heading"><CalendarDays size={18} /><h3>Earlier slot offers</h3></div>
                {waitlistOffers.filter((offer) => offer.status === "offer_sent").length === 0 ? (
                  <p className="console-empty-inline">No active offers. New openings will appear here.</p>
                ) : (
                  <div className="console-record-list">
                    {waitlistOffers.filter((offer) => offer.status === "offer_sent").map((offer) => (
                      <article key={offer.id}>
                        <div><strong>{new Date(offer.slot_start).toLocaleString()}</strong><span>Offer expires {new Date(offer.expires_at).toLocaleTimeString()}</span></div>
                        <div className="console-offer-actions">
                          <button type="button" onClick={() => respondToOffer(offer.id, "accept")}>Accept</button>
                          <button type="button" onClick={() => respondToOffer(offer.id, "decline")}>Decline</button>
                        </div>
                      </article>
                    ))}
                  </div>
                )}
              </section>
            </div>
          </section>
        )}

        {activeSection === "assistant" && (
          <section className="console-section console-assistant-section">
            <div className="console-page-heading">
              <p className="console-eyebrow">HERE TO HELP</p>
              <h2>Ask your clinic assistant.</h2>
              <p>Get help with booking and everyday clinic questions.</p>
            </div>
            <section className="console-assistant-card">
              <div className="console-assistant-heading"><span><MessageCircle size={19} /></span><div><h3>Clinic assistant</h3><p>General guidance only. It does not diagnose or prescribe.</p></div></div>
              <div className="console-chat-history" aria-live="polite">
                {chatMessages.length === 0 ? <p className="console-chat-empty">Ask about appointments, clinic reception, or your visit information.</p> :
                  chatMessages.map((message, index) => (
                    <div key={`${message.role}-${index}`} className={`console-chat-message ${message.role === "patient" ? "is-patient" : "is-assistant"}`}>{message.content}</div>
                  ))}
                {chatLoading && <p className="console-chat-loading">Assistant is responding…</p>}
              </div>
              <form onSubmit={sendChat} className="console-chat-form">
                <input value={chatInput} onChange={(event) => setChatInput(event.target.value)} placeholder="Ask about booking or clinic services…" aria-label="Message the clinic assistant" />
                <button type="submit" className="console-primary-button" disabled={chatLoading || !chatInput.trim()}>Send <ChevronRight size={15} /></button>
              </form>
            </section>
          </section>
        )}
      </div>
    </AppLayout>
  );
}

export default PatientConsole;
