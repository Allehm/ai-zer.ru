# referral.py
import uuid
from datetime import datetime
from sqlalchemy import func,  String, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin

class Referral(Base, UUIDMixin):
    __tablename__ = "referrals"

    referrer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    referred_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # статус: "registered", "subscribed" и т.д.
    status: Mapped[str] = mapped_column(String(20), default="registered")

    referrer: Mapped["User"] = relationship(foreign_keys=[referrer_id], backref="referrals_made")
    referred: Mapped["User"] = relationship(foreign_keys=[referred_user_id], backref="referral_source")