"""
Пользователи и OAuth-привязки.
"""
import uuid
from datetime import datetime
from typing import List, Optional
from sqlalchemy import String, Boolean, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin, TimestampMixin

class User(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Связи
    oauth_accounts: Mapped[List["UserOAuth"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    roles: Mapped[List["UserRole"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    subscription: Mapped[Optional["Subscription"]] = relationship(back_populates="user", uselist=False)
    usage_logs: Mapped[List["UsageLog"]] = relationship(back_populates="user")
    tasks: Mapped[List["AnalysisTask"]] = relationship(back_populates="user")
    integrations: Mapped[List["Integration"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    bonus_balance: Mapped[Optional["BonusBalance"]] = relationship(back_populates="user", uselist=False)
    bonus_transactions: Mapped[List["BonusTransaction"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    work_logs: Mapped[List["WorkLog"]] = relationship(back_populates="user", cascade="all, delete-orphan")

class UserOAuth(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "user_oauth"

    user_id: Mapped[uuid.UUID] = mapped_column(foreign_key="users.id", nullable=False)
    provider: Mapped[str] = mapped_column(String(20))  # "yandex" или "google"
    provider_user_id: Mapped[str] = mapped_column(String(255))
    access_token: Mapped[str] = mapped_column(String(1024))  # зашифрован
    refresh_token: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="oauth_accounts")