from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from core.models.notification import Notification, UserNotification, NotificationType
from core.models.user import User

class NotificationService:

    @staticmethod
    async def get_unread_notifications(db: AsyncSession, user: User) -> List[Notification]:
        """Получить активные уведомления, которые ещё не прочитаны пользователем."""
        subquery = select(UserNotification.notification_id).where(
            UserNotification.user_id == user.id,
            UserNotification.read == True
        ).subquery()

        result = await db.execute(
            select(Notification).where(
                Notification.is_active == True,
                Notification.id.notin_(subquery)
            )
        )
        return result.scalars().all()

    @staticmethod
    async def mark_read(db: AsyncSession, user: User, notification_id: str):
        """Отметить уведомление прочитанным."""
        user_notif = UserNotification(
            notification_id=notification_id,
            user_id=user.id,
            read=True,
            read_at=func.now()
        )
        db.add(user_notif)
        await db.commit()