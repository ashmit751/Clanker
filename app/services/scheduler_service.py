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
    """Check database for tasks and classified reminders (daily morning & specific)."""
    global active_notifications
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        # 1. Overdue or due tasks
        due_tasks = (
            db.query(Task)
            .filter(Task.status == "pending", Task.due_date <= now, Task.due_date.isnot(None))
            .all()
        )
        for task in due_tasks:
            key = f"task_{task.id}"
            if not any(n.get("key") == key for n in active_notifications):
                logger.info(f"Triggering reminder notification for task: {task.title}")
                active_notifications.append({
                    "key": key,
                    "task_id": task.id,
                    "category": "task",
                    "title": task.title,
                    "description": task.description or "",
                    "priority": task.priority,
                    "timestamp": now.isoformat(),
                    "spoken": False,
                })

        # 2. Classified Reminders: Daily Morning Routine, Specific Timed Reminders, & Interval Routines
        from app.services.reminder_service import reminder_service
        due_reminders = reminder_service.get_due_reminders(db)
        for rem in due_reminders:
            if rem.category == "interval":
                key = f"interval_{rem.id}_{int(datetime.utcnow().timestamp() // 15)}"
                cat_label = f"ROUTINE EVERY {rem.interval_minutes}M"
                priority = "high"
            elif rem.category == "daily":
                key = f"reminder_{rem.id}_daily"
                cat_label = "DAILY MORNING"
                priority = "high"
            else:
                key = f"reminder_{rem.id}_specific"
                cat_label = "TIMED ALERT"
                priority = "medium"

            if not any(n.get("key") == key for n in active_notifications):
                spoken = rem.spoken_phrase or f"Reminder: {rem.title}"
                logger.info(f"Triggering {cat_label}: {rem.title} (spoken: '{spoken}')")
                active_notifications.append({
                    "key": key,
                    "reminder_id": rem.id,
                    "category": rem.category,
                    "title": rem.title,
                    "display_title": f"[{cat_label}] {rem.title}",
                    "description": rem.description or "",
                    "spoken_phrase": spoken,
                    "priority": priority,
                    "timestamp": datetime.now().isoformat(),
                    "spoken": False,
                })
                # Mark as fired (for intervals, updates last_fired_at; for daily updates last_fired_date; for specific completes)
                reminder_service.mark_fired(db, rem.id)

    except Exception as e:
        logger.error(f"Error checking reminders: {e}")
    finally:
        db.close()


def process_scheduled_posts():
    """Check database for approved scheduled posts that are due for publishing."""
    from app.models.scheduled_post import ScheduledPost
    from app.services.publishing_service import publishing_service
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        # Posts must be explicitly approved by user
        due_posts = (
            db.query(ScheduledPost)
            .filter(
                ScheduledPost.status == "approved",
                ScheduledPost.approved_by_user == True,
                (ScheduledPost.scheduled_time.is_(None)) | (ScheduledPost.scheduled_time <= now),
            )
            .all()
        )
        for post in due_posts:
            logger.info(f"Processing scheduled post #{post.id} ('{post.title}') for {post.channel_name}")
            res = publishing_service.execute_publish(db, post.id)
            if res.get("success"):
                logger.info(f"Successfully published post #{post.id} ({post.platform}): {res.get('platform_post_url')}")
            else:
                logger.error(f"Failed to publish post #{post.id}: {res.get('error')}")
    except Exception as e:
        logger.error(f"Error processing scheduled posts: {e}")
    finally:
        db.close()


class SchedulerService:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()

    def start(self):
        # Run reminders check every 15 seconds
        self.scheduler.add_job(check_reminders, "interval", seconds=15, id="check_reminders")
        # Run scheduled post queue every 30 seconds
        self.scheduler.add_job(process_scheduled_posts, "interval", seconds=30, id="process_scheduled_posts")
        self.scheduler.start()
        logger.info("Scheduler started (reminders every 15s, post queue every 30s)")

        # Initialize workflow automation scheduler
        try:
            from app.services.workflow_scheduler import workflow_scheduler
            workflow_scheduler.set_scheduler(self.scheduler)
            workflow_scheduler.sync_all_active_workflows()
        except Exception as e:
            logger.error(f"Failed to initialize workflow_scheduler: {e}")

    def stop(self):
        if self.scheduler.running:
            self.scheduler.shutdown()


scheduler_service = SchedulerService()

