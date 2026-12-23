# Clinic Automation

A modular AI-powered clinic management and patient engagement SaaS platform. This repository is separate from the existing MediBot project.

## Phase 1 foundation

Implemented:
- Separate React + Tailwind CSS frontend
- FastAPI backend
- SQLAlchemy and SQLite
- Clinic-level tenant isolation
- JWT authentication
- Doctor and patient role model
- Health and authentication APIs
- Basic doctor and patient route shell

Remaining:
- None — all seven implementation phases are complete

## Phase 2 core clinic management

Implemented:
- Passwordless patient access using emailed one-time codes; new patients provide a name and are assigned to the configured default clinic
- Patient profile and profile updates
- Tenant-isolated patient directory
- Appointment booking, cancellation and rescheduling
- Double-booking protection for doctor time slots
- Doctor and patient appointment views
- Today schedule and active patient counts
- Patient visit history
- Doctor-recorded symptoms, diagnoses, prescriptions, follow-up instructions and consultation notes
- The last 10 visits available to authorized doctor profiles

## Phase 3 AI integration

Implemented:
- LangGraph-centralized patient, receptionist and appointment routing
- NVIDIA Nemotron configuration through `NVIDIA_API_KEY`, `NVIDIA_BASE_URL` and `NVIDIA_MODEL`
- Read-only patient chat context from appointments and visit follow-up instructions
- Tenant-isolated SQLite chat history
- Patient-safe AI chat UI
- Deterministic appointment changes remain behind backend authorization and validation
- Explicit safeguards prevent diagnosis, prescriptions and clinical decisions in chat prompts

## Phase 4 smart waitlist

Implemented:
- Patient waitlist registration with doctor, duration and preferred-time preferences
- Cancellation-triggered slot recovery
- Priority and doctor-preference eligibility filtering
- Duplicate-offer and double-booking protection
- Patient accept and decline actions
- Configurable 30-minute offer expiry window
- Automatic next-patient offer when an offer expires or is declined
- Waitlist audit history
- Doctor waitlist statistics and conversion counts

## Phase 5 patient reminders

Implemented:
- Celery configuration reading `REDIS_URL`; memory broker is used only when Redis is not configured
- Celery Beat polling for due reminders
- Gmail SMTP integration with secure environment credentials
- Appointment confirmation and upcoming-appointment reminders
- Configurable follow-up reminders
- Retry tracking and notification status persistence
- Provider abstraction for future WhatsApp or other notification channels
- Patient reminder-status UI

## Phase 6 daily reports

Implemented:
- Doctor-only daily report endpoint
- SQLite-derived appointment, waitlist, registration and availability metrics
- Dashboard date selection
- Completed, cancelled, missed, upcoming and total appointment counts
- Waitlist offers and successful conversions
- 30-minute available-slot calculation across 08:00-18:00
- Optional AI observations generated only from backend-calculated metrics

## Run backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Configure SMTP in .env for patient email codes
uvicorn app.main:app --reload --port 8001
```

API docs: http://localhost:8001/docs

## Run frontend

```powershell
cd frontend
npm install
npm start
```

Patient portal: http://localhost:3000
Clinician sign-in and dashboard: http://localhost:3000/doctor (also available at `/doctors`)

## Phase 7 testing and hardening

Implemented:
- JWT tenant and role regression tests
- Password hash and access-token tests
- LangGraph fallback routing test
- Protected-route authorization tests
- SQLite WAL mode and foreign-key enforcement
- SQLite busy timeout for concurrent requests
- Security response headers
- Production secret and CORS startup validation
- Consistent SQLite online backup utility
- Database recovery and API documentation

Run all backend tests:

```powershell
cd backend
.venv\Scripts\python.exe -m pytest -q
```

Create a database backup:

```powershell
cd backend
.venv\Scripts\python.exe scripts\backup_database.py
```

## MCP integrations

A FastMCP server is available at [backend/app/mcp_servers/clinic_integrations](/D:/Ishan%20backup%2023.11.2026/clinic-automation/backend/app/mcp_servers/clinic_integrations).

It exposes Gmail SMTP and Google Calendar tools. The LangGraph appointment and reminder agents and Celery reminder delivery call the server through the official MCP Python client. Configure credentials from its `.env.example`; VS Code uses stdio and the server also supports Streamable HTTP.
