# Database Schema

SQLite is the initial production-compatible local database. SQLAlchemy manages the schema.

Core groups:
- `clinics` and `users`: tenant and RBAC identity
- `patients`: clinic-owned patient profiles
- `appointments`: doctor, patient and scheduled-slot records
- `patient_visits`: authorized clinical visit history
- `chat_messages`: tenant-isolated assistant conversation history
- `waitlist_entries`, `waitlist_offers`, `waitlist_audit`: waitlist allocation and audit trail
- `reminders`: appointment and follow-up notification status

## Backup

```powershell
cd backend
.venv\Scripts\python.exe scripts\backup_database.py
```

Backups are written to `backups/`. Schedule this command outside application peak hours and test restoration periodically.

## Recovery

Stop the application and Celery workers, restore the selected `.db` backup copy over `data/clinic.db`, then restart FastAPI and workers.

Before moving to a network database, validate SQLite concurrency, backup retention and operational ownership. Database URL selection remains SQLAlchemy-configurable but PostgreSQL is not enabled by this implementation.
