"""
Задачи разработки, созданные из обращений.
"""
import uuid
from typing import Optional
from sqlalchemy import String, Text, Enum as SQLEnum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin, TimestampMixin
import enum

class DevTaskStatus(str, enum.Enum):
    BACKLOG = "backlog"
    IN_PROGRESS = "in_progress"
    DONE = "done"

class DevTask(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "dev_tasks"

    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("support_tickets.id"), unique=True, nullable=False)
    priority: Mapped[str] = mapped_column(String(10), default="medium")  # low, medium, high, critical
    component: Mapped[str] = mapped_column(String(100))  # например "analyzers.seo"
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[DevTaskStatus] = mapped_column(SQLEnum(DevTaskStatus), default=DevTaskStatus.BACKLOG)

    ticket: Mapped["SupportTicket"] = relationship(back_populates="dev_task")