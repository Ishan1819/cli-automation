from datetime import datetime

from sqlalchemy.orm import Session

from app.models.commerce import Notification


def create_notification(
    db: Session,
    user_id: int,
    notification_type: str,
    title: str,
    message: str,
) -> Notification:
    notification = Notification(
        user_id=user_id,
        type=notification_type,
        title=title,
        message=message,
        is_read=False,
        created_at=datetime.now(),
    )
    db.add(notification)
    return notification
