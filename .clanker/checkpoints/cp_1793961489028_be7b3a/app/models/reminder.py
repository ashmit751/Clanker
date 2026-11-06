"""
Reminder SQLAlchemy model.
Supports two classifications:
- 'daily': recurring morning briefing / daily checklist items (repeats every day at specified time, e.g. 09:00)
- 'specific': one-time or time-targeted reminders set during conversation
"""
from datetime import datetime, date
from typing import Optional
from sqlalchemy import String, Text, DateTime, Date, Integer, Boolean
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, default="")
    
    # Classification: 'daily' | 'specific' | 'interval'
    category: Mapped[str] = mapped_column(String(20), default="specific")
    
    # For daily reminders: time of day in 24hr format "HH:MM" (e.g. "09:00")
    daily_time: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    
    # Last date this daily reminder was triggered to prevent duplicate alerts on the same day
    last_fired_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    
    # For specific reminders: exact target datetime
    target_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # For interval / recurring allowances (e.g. repeat every 5 minutes)
    interval_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_fired_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    spoken_phrase: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    action_type: Mapped[Optional[str]] = mapped_column(String(50), default="speak")
    
    # Status: 'active' | 'completed' | 'dismissed'
    status: Mapped[str] = mapped_column(String(20), default="active")
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
