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

Patient bookings use 30-minute appointments with start times every 15 minutes
between 08:00 and 18:00. `GET /api/v1/appointments/availability` returns only
availability for a selected doctor and day. The patient queue endpoint reports a
schedule-based token order and estimated wait; it does not expose other patients'
details or replace in-clinic check-in. After a booking, the backend sends an
appointment confirmation to the patient's registered email through the configured
SMTP account. If delivery fails, it reports that status and schedules a retry;
the Celery worker and beat service must be running for retries and upcoming reminders.

For Gmail SMTP, use a Google App Password (with 2-Step Verification enabled), not your
regular Gmail password. `EMAIL_FROM` should be the authenticated Gmail address or a
verified send-as alias. Returning patients request a code with their email alone.
First-time patients also provide their name; the backend assigns them to the clinic
configured by `DEFAULT_PATIENT_CLINIC_NAME` (default: `Test`). If a request returns successfully but no
message arrives, check Spam/Promotions; SMTP delivery errors are logged by error type
and SMTP response code without logging the recipient or verification code.
