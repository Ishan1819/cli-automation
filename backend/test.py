from google_auth_oauthlib.flow import InstalledAppFlow
import os

SCOPES = ["https://www.googleapis.com/auth/calendar"]

credentials_file = "./credentials/credentials.json"
token_file = "./credentials/token.json"

flow = InstalledAppFlow.from_client_secrets_file(
    credentials_file,
    SCOPES
)

creds = flow.run_local_server(port=0)

with open(token_file, "w") as token:
    token.write(creds.to_json())

print("Google Calendar authorization successful!")