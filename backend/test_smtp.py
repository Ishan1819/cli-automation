import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from dotenv import dotenv_values


def main() -> int:
    settings = dotenv_values(Path(__file__).resolve().parent / ".env")
    smtp_host = (settings.get("SMTP_SERVER") or "smtp.gmail.com").strip()
    try:
        smtp_port = int(settings.get("SMTP_PORT") or "587")
    except ValueError:
        print("SMTP_PORT in backend/.env must be a number.")
        return 2

    username = (settings.get("SMTP_USERNAME") or "").strip()
    password = (settings.get("SMTP_PASSWORD") or "").strip()
    sender = (settings.get("EMAIL_FROM") or username).strip()
    if not username or not password:
        print("Set SMTP_USERNAME and SMTP_PASSWORD in backend/.env first.")
        return 2

    recipient = input("Send a test email to: ").strip()
    if not recipient:
        print("A recipient email address is required.")
        return 2

    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = "Aetheris SMTP delivery test"
    message.set_content(
        "This is a test message from the Aetheris clinic application. "
        "If you received it, Gmail SMTP delivery is working."
    )

    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(
                smtp_host,
                smtp_port,
                timeout=20,
                context=ssl.create_default_context(),
            ) as smtp:
                smtp.login(username, password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as smtp:
                smtp.ehlo()
                smtp.starttls(context=ssl.create_default_context())
                smtp.ehlo()
                smtp.login(username, password)
                smtp.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        print(
            f"SMTP authentication failed (code {exc.smtp_code}). "
            "For Gmail, use an App Password with 2-Step Verification enabled."
        )
        return 1
    except smtplib.SMTPRecipientsRefused:
        print("SMTP rejected the recipient. Check the recipient and sender address.")
        return 1
    except smtplib.SMTPResponseException as exc:
        print(f"SMTP server rejected the request (code {exc.smtp_code}).")
        return 1
    except smtplib.SMTPException as exc:
        print(f"SMTP protocol error ({type(exc).__name__}).")
        return 1
    except OSError as exc:
        print(f"Could not connect to the SMTP server ({type(exc).__name__}).")
        return 1

    print("SMTP accepted the test email. Check Inbox, Spam, and Promotions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
