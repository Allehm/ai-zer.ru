"""
Аддоны (дополнительные платные функции).
"""
import uuid
from datetime import datetime
from typing import List, Optional
from sqlalchemy import String, Integer, Boolean, DateTime, Numeric, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin, TimestampMixin

class Addon(Base, UUIDMixin):
    __tablename__ = "addons"

    name: Mapped[str] = mapped_column(String(255))
    slug: Mapped[str] = mapped_column(String(100), unique=True)  # "yandex_metrika"
    description: Mapped[str] = mapped_column(String(1024), default="")
    price_monthly: Mapped[float] = mapped_column(Numeric(10, 2))  # для месячной подписки
    price_yearly: Mapped[float] = mapped_column(Numeric(10, 2))    # для годовой
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    subscriptions: Mapped[List["SubscriptionAddon"]] = relationship(back_populates="addon")


class SubscriptionAddon(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "subscription_addons"

    subscription_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subscriptions.id"), nullable=False)
    addon_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("addons.id"), nullable=False)
    start_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    monthly_usage: Mapped[int] = mapped_column(Integer, default=0)  # лимиты аддона
    daily_usage: Mapped[int] = mapped_column(Integer, default=0)

    subscription: Mapped["Subscription"] = relationship(back_populates="addons")
    addon: Mapped["Addon"] = relationship(back_populates="subscriptions")