import uuid
from datetime import date, datetime
from typing import Optional
from sqlalchemy import func,  String, Integer, Date, DateTime, ForeignKey, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, UUIDMixin

class TrafficSnapshot(Base, UUIDMixin):
    __tablename__ = "traffic_snapshots"

    integration_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("integrations.id"), nullable=False)
    page_url: Mapped[str] = mapped_column(String(2048))
    date: Mapped[date] = mapped_column(Date)
    visits: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(20))  # "metrika", "gsc", "ga4"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class WorkAnalysis(Base, UUIDMixin):
    __tablename__ = "work_analysis"

    work_log_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_logs.id"), nullable=False)
    traffic_snapshot_before: Mapped[uuid.UUID] = mapped_column(ForeignKey("traffic_snapshots.id"), nullable=False)
    traffic_snapshot_after: Mapped[uuid.UUID] = mapped_column(ForeignKey("traffic_snapshots.id"), nullable=False)
    visits_change_pct: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())