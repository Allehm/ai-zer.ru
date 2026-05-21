import uuid
from datetime import date, datetime
from typing import Optional
from sqlalchemy import func,  String, Date, Text, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin

class WorkLog(Base, UUIDMixin):
    __tablename__ = "work_logs"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    page_url: Mapped[str] = mapped_column(String(2048))
    work_date: Mapped[date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(String(100))  # например "meta_tags", "content"
    description: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="work_logs")