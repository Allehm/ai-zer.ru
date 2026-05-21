# bonus.py
import uuid
from decimal import Decimal
from datetime import datetime
from sqlalchemy import func,  Numeric, String, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin

class BonusBalance(Base, UUIDMixin):
    __tablename__ = "bonus_balances"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)

    user: Mapped["User"] = relationship(back_populates="bonus_balance")

class BonusTransaction(Base, UUIDMixin):
    __tablename__ = "bonus_transactions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    type: Mapped[str] = mapped_column(String(20))  # "credit", "debit"
    description: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="bonus_transactions")