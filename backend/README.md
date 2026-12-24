# Clinic Automation Backend

FastAPI, SQLAlchemy, SQLite, JWT and RBAC foundation.

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Configure Gmail App Password in SMTP_PASSWORD and set SMTP_USERNAME / EMAIL_FROM
uvicorn app.main:app --reload --port 8001
```

Patients use email one-time codes at the frontend root; clinician password sign-in and
registration are available at `/doctor`. Clinician registration asks for the doctor's
name, specialty, email, and password; it does not create a clinic or ask for a clinic
name or slug.
New patient and doctor accounts are assigned to the configured default clinic.
To test SMTP independently, run `python test_smtp.py` from the backend directory.
To list registered patients and doctors with their email and sign-in method, run
`python list_accounts.py` from the backend directory. Passwords and other secrets are
not displayed.
If the database already contains records under multiple clinics, first back up the
database configured by `DATABASE_URL` and stop the backend, then run
`python consolidate_clinics.py` to preview the merge. Run
`python consolidate_clinics.py --apply` and type `MERGE` to move existing clinic
records into the configured default clinic and remove the extra clinic rows. Users
will need to sign in again afterward.

Patient authentication has three OTP operations: `POST /api/v1/auth/patient/login`
(email only), `POST /api/v1/auth/patient/signup` (name and email), and
`POST /api/v1/auth/patient/verify-otp` (email and code). Doctors use the separate
`/api/v1/auth/doctor/login` and `/api/v1/auth/doctor/register` operations. Successful
sign-in stores signed access and refresh tokens in HttpOnly browser cookies; refreshes
use `POST /api/v1/auth/refresh`. Authentication does not currently require Redis; the
Redis token-store implementation and configuration are retained but are not used by
these session routes. These stateless sessions cannot be revoked server-side before
their tokens expire; sign-out clears the browser cookies.

Patient bookings use 15-minute appointments with start times every 15 minutes
between 08:00 and 18:00. `GET /api/v1/appointments/availability` returns only
availability for a selected doctor and day. The patient queue endpoint reports a
schedule-based token order and estimated wait; it does not expose other patients'
details or replace in-clinic check-in. After a booking, the backend sends an
appointment confirmation to the patient's registered email through the configured
SMTP account. If delivery fails, it reports that status and schedules a retry;
the Celery worker and beat service must be running for retries and upcoming reminders.
Doctors can expand an appointment in today's schedule to review a patient's ten most
recent visit notes and save or update the current visit's doctor-entered title and
consultation notes.

For Gmail SMTP, use a Google App Password (with 2-Step Verification enabled), not your
regular Gmail password. `EMAIL_FROM` should be the authenticated Gmail address or a
verified send-as alias. Returning patients request a code with their email alone.
First-time patients also provide their name; the backend assigns them to the clinic
configured by `DEFAULT_PATIENT_CLINIC_NAME` (default: `Test`). If a request returns successfully but no
message arrives, check Spam/Promotions; SMTP delivery errors are logged by error type
and SMTP response code without logging the recipient or verification code.

## Google Calendar

The doctor dashboard can connect one Google Calendar account for the clinic. Google
Calendar invitations are created after an appointment is saved; Google API failures
do not undo bookings and are retried by Celery. Patients receive the normal clinic
confirmation email plus 24-hour and 1-hour reminders. Calendar invitations are sent
to the patient's registered email and do not require a Google account. Event content
includes the clinic, doctor, appointment time, duration, and clinic location; visit
reasons and medical records are never sent to Google Calendar.

In Google Cloud Console, enable the Google Calendar API, configure the OAuth consent
screen, and create a **Web application** OAuth client. During development, add this
exact authorized redirect URI:

```text
http://localhost:8001/api/v1/auth/google/callback
```

In production, set `GOOGLE_REDIRECT_URI` to the same callback path on the deployed
HTTPS backend, for example
`https://api.example.com/api/v1/auth/google/callback`, and register that exact URI in
Google Cloud Console. The backend port is 8001 in this project; routes are mounted
under `/api/v1`. The requested scopes are `calendar.events`, `openid`, and `email`:
the Calendar scope manages events, while the identity scopes are used only to display
the verified connected-account email.

Set these variables in the backend `.env` (or deployment secret manager):

```text
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://localhost:8001/api/v1/auth/google/callback
GOOGLE_TOKEN_ENCRYPTION_KEY=
FRONTEND_URL=http://localhost:3000
CLINIC_TIMEZONE=Asia/Kolkata
```

For production, also set `ENVIRONMENT=production`, `CORS_ORIGINS` to the exact
frontend origin(s), and `FRONTEND_URL` to the deployed frontend HTTPS URL. Build the
frontend with `REACT_APP_API_BASE_URL=https://api.example.com/api/v1`. Configure the
Google OAuth consent screen for production and complete Google's verification
requirements for the requested scopes before allowing general users to connect.

Generate a Fernet encryption key once with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
Keep the same key in a production secret manager across restarts and deployments;
changing or losing it makes stored refresh tokens unreadable. Never commit `.env`,
OAuth client secrets, or encryption keys. Google credentials and refresh tokens are
stored server-side; refresh tokens are encrypted before they enter the database.
Set the clinic's physical address in the doctor dashboard before syncing events.

New OAuth state/connection tables and additive appointment/clinic columns are created
by the existing startup migration path. Back up the database before deploying schema
changes. Run both the Celery worker and beat process for retries and reminders:

```powershell
celery -A app.tasks.celery_app.app worker --loglevel=info
celery -A app.tasks.celery_app.app beat --loglevel=info
```

## Appointment administration and waitlist

Approved administrators sign in at `/admin` in the frontend. Set `ADMIN_EMAILS` to
the comma-separated list of administrator email addresses before creating admin
accounts; registration is denied for addresses outside this allowlist. Administrators
can confirm a no-show only after `NO_SHOW_GRACE_PERIOD_MINUTES` (default 15) and can
book a replacement only after recording the patient's confirmation. The original
no-show stays in appointment history.

Only explicit cancellations offer the released future slot to a waitlisted patient.
Offers expire after `WAITLIST_OFFER_WINDOW_MINUTES` (default 30); the Celery beat
process advances an expired or rejected offer to the next eligible patient. Offer
emails include one-time Yes/No buttons. Accepting by email books the slot and sends
the normal appointment-confirmation email. The patient portal refreshes availability
periodically; a slot stays unavailable while it is offered or booked, and becomes
available when the offer process releases it. Use
`CLINIC_BREAKS` for comma-separated `HH:MM-HH:MM` clinic breaks, for example
`12:00-13:00,15:30-15:45`. Breaks and offer holds are excluded from booking
availability.
