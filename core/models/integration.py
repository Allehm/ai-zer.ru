"""
Подключённые внешние сервисы пользователя.
"""
import uuid
from datetime import datetime
from typing import Optional
from sqlalchemy import String, DateTime, Boolean, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin, TimestampMixin

class Integration(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "integrations"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String(50))  # yandex_webmaster, yandex_metrika, gsc, ga4
    credentials: Mapped[dict] = mapped_column(JSON, default=dict)  # токены (зашифрованы) и доп.параметры
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_sync: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="integrations")