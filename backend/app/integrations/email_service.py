import smtplib
from email.message import EmailMessage
from app.core.config import get_settings


def send_email(to_email: str, subject: str, body: str, html_body: str | None = None) -> None:
    settings = get_settings()
    if not settings.smtp_username or not settings.smtp_password:
        raise RuntimeError("Gmail SMTP credentials are not configured")
    message = EmailMessage()
    message["From"] = settings.email_from or settings.smtp_username
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)
    if html_body:
        message.add_alternative(html_body, subtype="html")
    with smtplib.SMTP(settings.smtp_server, settings.smtp_port, timeout=20) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)
