"""
Reminder service layer.
Handles CRUD and queries for daily morning reminders and specific timed reminders.
"""
from datetime import datetime, date
from typing import Optional, List
from sqlalchemy.orm import Session
from sqlalchemy import select, or_, and_
from app.models.reminder import Reminder
from app.core.logging import get_logger

logger = get_logger(__name__)


class ReminderService:

    def create_reminder(
        self,
        db: Session,
        title: str,
        category: str = "specific",  # 'daily' | 'specific' | 'interval'
        description: str = "",
        daily_time: Optional[str] = "09:00",
        target_time: Optional[datetime] = None,
        interval_minutes: Optional[int] = None,
        spoken_phrase: Optional[str] = None,
        action_type: str = "speak",
    ) -> Reminder:
        """Create a new daily, specific, or interval recurring reminder."""
        norm_cat = category.lower().strip()
        if norm_cat in ("interval", "recurring", "allowance", "routine"):
            norm_cat = "interval"
            int_mins = max(1, int(interval_minutes or 5))
            spoken = (spoken_phrase or title).strip()
        else:
            int_mins = None
            spoken = spoken_phrase.strip() if spoken_phrase else None

        now = datetime.now()
        current_time_str = now.strftime("%H:%M")
        today_date = now.date()

        # If a daily reminder is created for a time that already passed today,
        # set last_fired_date = today so it starts tomorrow rather than firing immediately
        initial_fired_date = None
        if norm_cat == "daily":
            target_daily_str = daily_time or "09:00"
            if target_daily_str <= current_time_str:
                initial_fired_date = today_date

        reminder = Reminder(
            title=title.strip(),
            description=description.strip(),
            category=norm_cat,
            daily_time=daily_time if norm_cat == "daily" else None,
            last_fired_date=initial_fired_date,
            target_time=target_time if norm_cat == "specific" else None,
            interval_minutes=int_mins,
            spoken_phrase=spoken,
            action_type=action_type,
            last_fired_at=datetime.utcnow() if norm_cat == "interval" else None,
            status="active",
        )
        db.add(reminder)
        db.commit()
        db.refresh(reminder)
        logger.info(f"Created {norm_cat} reminder: '{reminder.title}' (ID: {reminder.id})")
        return reminder

    def list_reminders(
        self,
        db: Session,
        category: Optional[str] = None,
        status: str = "active",
    ) -> List[Reminder]:
        """List reminders filtered by category and status."""
        query = select(Reminder)
        if status:
            query = query.where(Reminder.status == status)
        if category and category.lower() != "all":
            query = query.where(Reminder.category == category.lower())
        query = query.order_by(Reminder.created_at.desc())
        return list(db.scalars(query).all())

    def get_due_reminders(self, db: Session) -> List[Reminder]:
        """
        Find all reminders currently due:
        1. Specific reminders whose target_time <= now and status == 'active'
        2. Daily reminders whose daily_time <= current time of day and haven't fired today
        3. Interval reminders whose interval_minutes have elapsed since last_fired_at
        """
        now = datetime.now()
        now_utc = datetime.utcnow()
        current_time_str = now.strftime("%H:%M")
        today_date = now.date()

        # 1. Specific due reminders
        specific_stmt = select(Reminder).where(
            Reminder.status == "active",
            Reminder.category == "specific",
            Reminder.target_time.isnot(None),
            Reminder.target_time <= now,
        )
        specific_due = list(db.scalars(specific_stmt).all())

        # 2. Daily due reminders
        daily_stmt = select(Reminder).where(
            Reminder.status == "active",
            Reminder.category == "daily",
            Reminder.daily_time.isnot(None),
            Reminder.daily_time <= current_time_str,
            or_(
                Reminder.last_fired_date.is_(None),
                Reminder.last_fired_date < today_date,
            ),
        )
        daily_due = list(db.scalars(daily_stmt).all())

        # 3. Interval recurring allowances
        interval_stmt = select(Reminder).where(
            Reminder.status == "active",
            Reminder.category == "interval",
            Reminder.interval_minutes.isnot(None),
            Reminder.interval_minutes > 0,
        )
        interval_candidates = list(db.scalars(interval_stmt).all())
        interval_due: List[Reminder] = []
        for rem in interval_candidates:
            ref_time = rem.last_fired_at or rem.created_at or now_utc
            elapsed_sec = (now_utc - ref_time).total_seconds()
            req_sec = (rem.interval_minutes or 5) * 60
            if elapsed_sec >= req_sec:
                interval_due.append(rem)

        return specific_due + daily_due + interval_due

    def mark_fired(self, db: Session, reminder_id: int) -> Optional[Reminder]:
        """Record that a reminder was fired to avoid repeat triggers."""
        reminder = db.get(Reminder, reminder_id)
        if not reminder:
            return None

        today_date = datetime.now().date()
        if reminder.category == "interval":
            reminder.last_fired_at = datetime.utcnow()
            # Remains active for the next interval cycle
        elif reminder.category == "daily":
            reminder.last_fired_date = today_date
        else:
            # Specific one-time reminder is marked completed
            reminder.status = "completed"

        db.commit()
        db.refresh(reminder)
        return reminder

    def dismiss(self, db: Session, reminder_id: int) -> bool:
        """Dismiss or delete a reminder."""
        reminder = db.get(Reminder, reminder_id)
        if not reminder:
            return False
        reminder.status = "dismissed"
        db.commit()
        return True

    def cancel_matching(self, db: Session, query: str) -> List[Reminder]:
        """Cancel active reminders matching a keyword query."""
        stmt = select(Reminder).where(
            Reminder.status == "active",
            or_(
                Reminder.title.ilike(f"%{query}%"),
                Reminder.description.ilike(f"%{query}%"),
                Reminder.spoken_phrase.ilike(f"%{query}%"),
            ),
        )
        matches = list(db.scalars(stmt).all())
        for rem in matches:
            rem.status = "dismissed"
        if matches:
            db.commit()
        return matches


reminder_service = ReminderService()
