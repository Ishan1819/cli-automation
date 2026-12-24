from app.integrations.email_service import send_email as send_smtp_email


class NotificationProvider:
    def send_email(
        self, to_email: str, subject: str, body: str, html_body: str | None = None
    ) -> None:
        raise NotImplementedError


class EmailNotificationProvider(NotificationProvider):
    def send_email(
        self, to_email: str, subject: str, body: str, html_body: str | None = None
    ) -> None:
        send_smtp_email(to_email, subject, body, html_body)


notification_provider = EmailNotificationProvider()
