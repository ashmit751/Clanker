"""
Reminder and Task Alert Scheduler Service.
Monitors overdue and due tasks to trigger timely notifications.
"""
import asyncio
from datetime import datetime
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from app.core.database import SessionLocal
from app.models.task import Task
from app.core.logging import get_logger

logger = get_logger(__name__)

# In-memory queue of pending notifications for the frontend HUD to poll
active_notifications: list[dict] = []


def check_reminders():
    """Check database for tasks that are due now or overdue."""
    global active_notifications
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        # Find pending tasks whose due_date is reached or passed
        due_tasks = (
            db.query(Task)
            .filter(Task.status == "pending", Task.due_date <= now, Task.due_date.isnot(None))
            .all()
        )
        for task in due_tasks:
            # Check if notification is already posted
            if not any(n["task_id"] == task.id for n in active_notifications):
                logger.info(f"Triggering reminder notification for task: {task.title}")
                active_notifications.append({
                    "task_id": task.id,
                    "title": task.title,
                    "description": task.description or "",
                    "priority": task.priority,
                    "timestamp": now.isoformat(),
                    "spoken": False,
                })
    except Exception as e:
        logger.error(f"Error checking reminders: {e}")
    finally:
        db.close()


class SchedulerService:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()

    def start(self):
        # Run check every 15 seconds
        self.scheduler.add_job(check_reminders, "interval", seconds=15, id="check_reminders")
        self.scheduler.start()
        logger.info("Reminder scheduler started (polling every 15s)")

    def stop(self):
        if self.scheduler.running:
            self.scheduler.shutdown()


scheduler_service = SchedulerService()
