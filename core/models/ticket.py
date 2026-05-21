"""
Система обращений (поддержка).
"""
import uuid
from datetime import datetime
from typing import List, Optional
from sqlalchemy import func,  String, Text, DateTime, Enum as SQLEnum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin, TimestampMixin
import enum

class TicketStatus(str, enum.Enum):
    NEW = "new"
    IN_PROGRESS = "in_progress"
    WAITING_CUSTOMER = "waiting_customer"
    RESOLVED = "resolved"
    CLOSED = "closed"
    CONVERTED_TO_DEV = "converted_to_dev"

class TicketCategory(str, enum.Enum):
    TECHNICAL = "technical"
    PAYMENT = "payment"
    GENERAL = "general"
    OTHER = "other"

class SupportTicket(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "support_tickets"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    subject: Mapped[str] = mapped_column(String(500))
    category: Mapped[TicketCategory] = mapped_column(SQLEnum(TicketCategory), default=TicketCategory.GENERAL)
    status: Mapped[TicketStatus] = mapped_column(SQLEnum(TicketStatus), default=TicketStatus.NEW)

    messages: Mapped[List["TicketMessage"]] = relationship(back_populates="ticket", cascade="all, delete-orphan")
    dev_task: Mapped[Optional["DevTask"]] = relationship(back_populates="ticket", uselist=False)

class TicketMessage(Base, UUIDMixin):
    __tablename__ = "ticket_messages"

    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("support_tickets.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)  # кто написал
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    ticket: Mapped["SupportTicket"] = relationship(back_populates="messages")