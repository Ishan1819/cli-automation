# Clinic Integrations MCP Server

FastMCP server for Gmail SMTP email and Google Calendar.

## Tools

Gmail:
- `gmail_send_email`
- `gmail_send_appointment_confirmation`
- `gmail_send_appointment_reminder`

Google Calendar:
- `google_calendar_list_events`
- `google_calendar_create_event`
- `google_calendar_update_event`
- `google_calendar_delete_event`
- `google_calendar_free_busy`

## Configuration

Copy `.env.example` to `.env` and configure:

- Gmail App Password credentials:
  - `SMTP_USERNAME`
  - `SMTP_PASSWORD`
  - `EMAIL_FROM`
Google Calendar tools use the clinic account connected from the doctor dashboard.
Configure the Web application OAuth client and encryption key in the backend `.env`,
then connect Google Calendar in the dashboard. No separate credentials JSON or
token file is used by this server.

## Run over stdio

```powershell
cd backend
python -m pip install -r requirements.txt
Copy-Item .env.example .env
Copy-Item app\mcp_servers\clinic_integrations\.env.example app\mcp_servers\clinic_integrations\.env
python app\mcp_servers\clinic_integrations\server.py
```

## Run over Streamable HTTP

```powershell
$env:MCP_TRANSPORT="streamable-http"
$env:MCP_PORT="8011"
python app\mcp_servers\clinic_integrations\server.py
```

The MCP endpoint is `http://127.0.0.1:8011/mcp`.

The LangGraph appointment agent uses the Calendar availability MCP tool. The
reminder agent and Celery reminder delivery use Gmail MCP tools. Calendar
create/update/delete tools use the same connected clinic account as appointment
synchronization; appointment writes remain deterministic in the clinic API.
