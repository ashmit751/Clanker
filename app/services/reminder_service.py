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
        category: str = "specific",  # 'daily' | 'specific'
        description: str = "",
        daily_time: Optional[str] = "09:00",
        target_time: Optional[datetime] = None,
    ) -> Reminder:
        """Create a new daily or specific reminder."""
        reminder = Reminder(
            title=title.strip(),
            description=description.strip(),
            category=category.lower(),
            daily_time=daily_time if category.lower() == "daily" else None,
            target_time=target_time if category.lower() == "specific" else None,
            status="active",
        )
        db.add(reminder)
        db.commit()
        db.refresh(reminder)
        logger.info(f"Created {category} reminder: '{reminder.title}' (ID: {reminder.id})")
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
        if category:
            query = query.where(Reminder.category == category.lower())
        query = query.order_by(Reminder.created_at.desc())
        return list(db.scalars(query).all())

    def get_due_reminders(self, db: Session) -> List[Reminder]:
        """
        Find all reminders currently due:
        1. Specific reminders whose target_time <= now and status == 'active'
        2. Daily reminders whose daily_time <= current time of day and haven't fired today
        """
        now = datetime.now()
        current_time_str = now.strftime("%H:%M")
        today_date = now.date()

        # Specific due reminders
        specific_stmt = select(Reminder).where(
            Reminder.status == "active",
            Reminder.category == "specific",
            Reminder.target_time.isnot(None),
            Reminder.target_time <= now,
        )
        specific_due = list(db.scalars(specific_stmt).all())

        # Daily due reminders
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

        return specific_due + daily_due

    def mark_fired(self, db: Session, reminder_id: int) -> Optional[Reminder]:
        """Record that a reminder was fired to avoid repeat triggers."""
        reminder = db.get(Reminder, reminder_id)
        if not reminder:
            return None

        today_date = datetime.now().date()
        if reminder.category == "daily":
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


reminder_service = ReminderService()
