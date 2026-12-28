# Phase 1 Architecture

The platform uses FastAPI with SQLAlchemy and SQLite. Every clinic and user belongs to a clinic tenant. JWT payloads contain the user subject, clinic ID and RBAC role. Authorization checks compare both the database tenant and role before protected operations.

The frontend uses React, Tailwind CSS and Axios. Authentication state is stored locally and attached to API requests through an interceptor.

Future phases add LangGraph agents, Celery reminders, WebSockets and reporting without replacing the modular backend service boundaries.
