import uuid
from datetime import datetime
from typing import List, Optional
from sqlalchemy import String, Boolean, DateTime, Enum as SQLEnum, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin, TimestampMixin
import enum

class NotificationType(str, enum.Enum):
    INFO = "info"
    WARNING = "warning"
    FEATURE = "feature"
    MAINTENANCE = "maintenance"

class Notification(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "notifications"

    title: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    type: Mapped[NotificationType] = mapped_column(SQLEnum(NotificationType), default=NotificationType.INFO)
    target_plan: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # для specific планов
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    start_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    end_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user_notifications: Mapped[List["UserNotification"]] = relationship(back_populates="notification")

class UserNotification(Base, UUIDMixin):
    __tablename__ = "user_notifications"

    notification_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("notifications.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    notification: Mapped["Notification"] = relationship(back_populates="user_notifications")

class UserNotificationSetting(Base, UUIDMixin):
    __tablename__ = "user_notification_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    email_notifications: Mapped[bool] = mapped_column(Boolean, default=True)
    push_notifications: Mapped[bool] = mapped_column(Boolean, default=False)