# API Documentation

FastAPI exposes interactive OpenAPI documentation at:

- Swagger UI: `http://localhost:8001/docs`
- OpenAPI JSON: `http://localhost:8001/openapi.json`

Protected routes require `Authorization: Bearer <JWT>`.

Role boundaries:
- `patient`: profile, own appointments, own visits, own chat, reminders and waitlist offers
- `doctor`: patient directory, appointments, visits, waitlist management, reminders and reports

Tenant boundaries are enforced by matching the JWT clinic ID and database owner ID on every protected clinic operation.
