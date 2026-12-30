# Clinova API

FastAPI backend for the Clinova frontend. SQLAlchemy maps the configured database tables; the app does not create or migrate the production schema.

## Setup

From `cl-au\backend`, create and activate a virtual environment, then install dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`DATABASE_URL` defaults to a SQLite database at `backend\data\clinova.db`. Set it in `.env` to use another SQLAlchemy-supported database.

## Run

```powershell
python -m uvicorn app.main:app --reload --log-level info --no-access-log
```

Each request is logged in the terminal with its method, path, status, and duration. OTP values are logged to the terminal only in development; SMS delivery must be configured before running outside development. Open `http://127.0.0.1:8000/docs` for the API docs and `http://127.0.0.1:8000/health` to verify the API and database connection.

## Twilio WhatsApp Sandbox

The incoming-message webhook is `POST /api/whatsapp/webhook`. Configure the Sandbox's **When a message comes in** URL as `https://<public-tunnel-host>/api/whatsapp/webhook` (for example, your ngrok HTTPS URL); Twilio cannot reach the local `127.0.0.1` address. The webhook validates Twilio's request signature using `TWILIO_AUTH_TOKEN`.

Patients can say “Hi” or ask to book, then choose the website or WhatsApp. Website guidance links to `FRONTEND_URL` and explains patient signup or phone-and-OTP login. WhatsApp booking checks for an active patient account, sends an OTP in the chat, and verifies it with the same single-use OTP service as patient login; no previous website login is required. Unknown numbers are directed to register and verify their phone on the website. After verification, the bot uses the active doctor directory, live slot service, and shared appointment booking service, then asks for confirmation before creating the appointment. Redis stores short-lived conversation and inbound-message deduplication state.

Set `FRONTEND_URL` to the public HTTPS Clinova website; localhost and non-HTTPS values are rejected when creating WhatsApp links. Set `PHONE_DEFAULT_COUNTRY_CODE` to the clinic's country calling code; it defaults to `+91` and is used to match legacy 10-digit Indian numbers with WhatsApp E.164 numbers. Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and `TWILIO_WHATSAPP_NUMBER` for Twilio. Website bookings and consultation completion add rows to the appointment-notification outbox. Before enabling the feature on an existing database, create its two tables once:

```powershell
python -m app.scripts.create_whatsapp_tables
```

Configure approved Twilio Content Template SIDs in `TWILIO_WHATSAPP_BOOKING_TEMPLATE_SID`, `TWILIO_WHATSAPP_REMINDER_TEMPLATE_SID`, and `TWILIO_WHATSAPP_FEEDBACK_TEMPLATE_SID`. The booking template variables are patient name, doctor name, date, time, and appointment ID. Reminder variables are patient name, doctor name, date, time, and reminder interval. Feedback variables are patient name, doctor name, and feedback URL. OTPs and conversational replies are sent as session messages; proactive notifications use these templates. Do not configure production template SIDs until their corresponding templates have been approved by Twilio.

Run both processes from the backend directory, in separate terminals, with Redis available:

```powershell
celery -A app.tasks.whatsapp_celery_app:app worker --loglevel=INFO --pool=solo
celery -A app.tasks.whatsapp_celery_app:app beat --loglevel=INFO
```

The worker polls the outbox every 30 seconds, sends booking confirmations and reminders, and sends a feedback link after consultation completion. Cancellation marks unsent reminders cancelled. There is no appointment reschedule API in the current backend, so rescheduling is not handled by this outbox yet.

Run the booking and appointment regression tests from this directory with:

```powershell
python -m pytest tests\test_whatsapp.py tests\test_appointments.py tests\test_consultations.py -q
```

For a manual WhatsApp check, send “Hi” and confirm the reply is only a welcome. Then ask to book an appointment to get the website/WhatsApp choices. For WhatsApp booking, test with a registered patient phone that has not logged in before: enter the delivered OTP, choose a listed doctor, date and available time, then reply YES. A phone without an active patient account should only receive the registration link. To test proactive notifications, book through the website with the worker and beat running, then complete a consultation to receive the feedback template link.

## Authentication

- `POST /auth/login` accepts an email and password for doctor, admin, or pharmacist accounts.
- `POST /auth/patient/signup` creates a patient profile using `full_name`, `phone`, `date_of_birth`, `gender`, and optional `blood_group`.
- `POST /auth/doctor/signup` submits a doctor account with profile details; `experience_start_year` is stored as `experience_years` and an admin must activate the account before login.
- `POST /auth/pharmacist/signup` submits a pharmacist account using name, email, password, and optional phone and join date; an admin must activate the account before login.
- `POST /auth/send-otp` accepts a registered patient's phone number and prints the OTP to the server console.
- `POST /auth/verify-otp` accepts the phone number and six-digit OTP.
- `POST /auth/refresh` rotates a refresh token and issues a new access token.
- `GET /auth/me` returns the signed-in user and requires a bearer access token.

Access tokens are signed JWTs and are checked against Redis. Refresh tokens are opaque, stored hashed in Redis, expire according to `REFRESH_TOKEN_EXPIRE_DAYS`, and can only be used once. Patient OTPs are single-use and expire after five minutes. Admin accounts are provisioned by an existing administrator; public admin signup is not available.

## Profiles and admin management

These endpoints require an admin bearer token:

- `/admin/doctors`, `/admin/staff`, and `/admin/patients` support `GET`, `POST`, and item-level `GET`, `PUT`, and `DELETE`.
- `/admin/clinic-settings` supports `GET` and `PUT`.
- Patients can read and update their own profile at `/patients/me/profile` with `GET` and `PATCH`.
- Doctors can read and update their own profile at `/doctors/me` with `GET` and `PATCH` (name, email, phone, specialty, qualification, working hours, experience, consultation fee, room, and an optional password). Updating a doctor through `/admin/doctors/{id}` creates a `profile_updated` notification for that doctor listing the changed fields; doctors read it on the Notifications tab.
- Doctor profile pictures are uploaded with `POST /doctors/me/avatar` (multipart form field `file`, JPEG/PNG/WebP/GIF, max 2 MB) and served from `/uploads`; the path is stored in `users.profile_picture`.

Creating a doctor through the admin profile endpoint or `/auth/doctor/signup` also creates their login account. Pharmacist staff entries need an email and password to enable login; pharmacist signup submissions must be activated through the admin staff endpoint. An initial admin account must already exist in `users`.

## Doctor schedules and slots

- Admin replaces a doctor's weekly schedule with `PUT /admin/doctors/{doctor_id}/schedules` and can read it with `GET`.
- When `doctors.opening_hours` is set in `h:mm AM/PM - h:mm AM/PM` format (for example, `9:00 AM - 6:00 PM`), availability is generated in 15-minute slots inside that daily range. The existing weekday schedule is used when `opening_hours` is empty.
- Admin manages leave dates at `/admin/doctors/{doctor_id}/leaves` using `GET`, `POST`, and item-level `DELETE`.
- `GET /doctors/{doctor_id}/slots?date=YYYY-MM-DD` returns available start times. Weekdays use Monday `0` through Sunday `6`; leave dates and non-cancelled appointments block slots.

## Appointments, queues, and waitlist

The waitlist endpoints map the existing `waiting_list` table (`patient_id`, `doctor_id`, `preferred_date`, `status`, `notified_at`, and `created_at`). No database schema change is needed for this phase.

- Patients book with `POST /appointments` and cancel their own booking with `DELETE /appointments/{appointment_id}`.
- `GET /appointments?scope=today|upcoming|all` lists the signed-in patient's or doctor's appointments; admins can list all appointments.
- Admin checks in a patient with `POST /admin/appointments/{appointment_id}/check-in`. This assigns the next token for that doctor and date.
- The doctor or an admin reads a doctor's checked-in queue at `GET /doctors/{doctor_id}/queue?date=YYYY-MM-DD`; patients see their own queue position at `GET /appointments/queue?date=YYYY-MM-DD`.
- Patients join a doctor's date-based waiting list with `POST /waitlist` (`doctor_id`, `preferred_date`) and view their entries with `GET /waitlist`.
- When a patient cancels, the earliest waiting entry for that doctor and date is marked `notified` and receives `notified_at`. The notification is available through the API; no email or SMS is sent.

## Consultations and history

The existing `consultations` table matches the API mapping; no database schema change is needed.

- A doctor starts a consultation for a checked-in appointment with `POST /appointments/{appointment_id}/consultation/start`, then saves notes, diagnosis, lab recommendations, and an optional follow-up date with `PUT /appointments/{appointment_id}/consultation`. Completing it marks the appointment `completed`.
- Patients read their own last 10 completed consultations at `GET /patients/me/history`.
- A doctor can read the last 10 completed consultations for a patient they have seen at `GET /patients/{patient_id}/history`. Patients may use that route only for their own patient ID.
- History is ordered by consultation start time, newest first.
- Feedback is collected at `POST /feedback` with the signed token from the WhatsApp link. Each completed appointment accepts one rating and optional comment.

## Prescriptions and pharmacy

- Doctors add medicine rows to a completed consultation with `POST /consultations/{consultation_id}/prescriptions`.
- Pharmacists use `GET /pharmacy/queue?search=...&status=pending|preparing|dispensed`; the default queue includes pending and preparing items grouped by consultation and patient.
- Pharmacists update an item with `PATCH /pharmacy/prescriptions/{prescription_id}/status`. Dispensed items appear at `GET /pharmacy/history`.
- Patients see their grouped prescription items and current statuses at `GET /patients/me/prescriptions`.

## Billing

- Completing a consultation creates a due invoice for the doctor's consultation fee, payable within seven days.
- Patients list invoices at `GET /invoices` and simulate payment with `POST /invoices/{invoice_id}/pay` using `cash`, `card`, or `upi`.
- Admin billing totals are available at `GET /admin/billing/totals`.

## Notifications and analytics

- `GET /notifications?limit=50` lists the signed-in user's notifications. Mark one read with `PATCH /notifications/{notification_id}/read`.
- Booking notifies the patient and doctor; prescription issuance and invoice creation notify the patient.
- Admins can read `GET /admin/analytics`: visits by week for the last eight weeks, all-time paid revenue, doctor appointment load for the next seven days, and new patients from the last seven days.

Run the backend tests with:

```powershell
pytest
```
