"""
Подписки и тарифные планы.
"""
import uuid
from datetime import datetime
from typing import List, Optional
from sqlalchemy import String, Integer, DateTime, Enum as SQLEnum, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin, TimestampMixin
import enum

class PlanEnum(str, enum.Enum):
    GUEST = "guest"
    FREE = "free"
    FREELANCER = "freelancer"
    PRO = "pro"
    AGENCY = "agency"
    ENTERPRISE = "enterprise"

class SubscriptionStatus(str, enum.Enum):
    ACTIVE = "active"
    CANCELLED = "cancelled"
    PAST_DUE = "past_due"

class Subscription(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "subscriptions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    plan: Mapped[PlanEnum] = mapped_column(SQLEnum(PlanEnum), default=PlanEnum.GUEST)
    status: Mapped[SubscriptionStatus] = mapped_column(SQLEnum(SubscriptionStatus), default=SubscriptionStatus.ACTIVE)
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    stripe_subscription_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    yookassa_payment_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    monthly_usage: Mapped[int] = mapped_column(Integer, default=0)
    daily_usage: Mapped[int] = mapped_column(Integer, default=0)
    last_daily_reset: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    user: Mapped["User"] = relationship(back_populates="subscription")
    addons: Mapped[List["SubscriptionAddon"]] = relationship(back_populates="subscription")