import app.models.scheduling
from app.database.connection import engine
from app.models.appointment_notifications import AppointmentFeedback, AppointmentNotification


def main() -> None:
    AppointmentNotification.__table__.create(engine, checkfirst=True)
    AppointmentFeedback.__table__.create(engine, checkfirst=True)


if __name__ == "__main__":
    main()
