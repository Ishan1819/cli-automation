from app.integrations.mcp_client import call_mcp_tool


class NotificationProvider:
    def send_email(self, to_email: str, subject: str, body: str) -> None:
        raise NotImplementedError


class EmailNotificationProvider(NotificationProvider):
    def send_email(self, to_email: str, subject: str, body: str) -> None:
        call_mcp_tool(
            "gmail_send_email",
            {"to_email": to_email, "subject": subject, "body": body},
        )


notification_provider = EmailNotificationProvider()
