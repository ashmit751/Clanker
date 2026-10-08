"""
Notification and Reminder polling API routes.
"""
from fastapi import APIRouter
from app.services.scheduler_service import active_notifications

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("/")
def get_notifications():
    """Retrieve all pending notifications."""
    return active_notifications


@router.post("/dismiss/{key}")
def dismiss_notification(key: str):
    """Dismiss a notification once shown/spoken."""
    global active_notifications
    for i, n in enumerate(active_notifications):
        if str(n.get("key")) == str(key) or str(n.get("task_id")) == str(key) or str(n.get("reminder_id")) == str(key):
            active_notifications.pop(i)
            return {"dismissed": True}
    return {"dismissed": False}
