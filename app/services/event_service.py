"""
Clanker Central Event Bus & State Event Management Service.
Coordinates system-wide notifications, real-time UI synchronization,
and execution audits across all subsystems.
"""
import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Callable, AsyncIterator
import threading

from app.core.logging import get_logger

logger = get_logger(__name__)


class EventService:
    """
    Central event dispatcher for Clanker.
    Maintains a thread-safe ring-buffer history of recent events,
    dispatches synchronous callbacks, and streams real-time SSE updates.
    """

    def __init__(self, max_history: int = 200):
        self.max_history = max_history
        self._history: List[Dict[str, Any]] = []
        self._subscribers: List[asyncio.Queue] = []
        self._sync_handlers: Dict[str, List[Callable[[Dict[str, Any]], None]]] = {}
        self._lock = threading.RLock()

    def subscribe_sync(self, event_type: str, handler: Callable[[Dict[str, Any]], None]) -> None:
        """Register a synchronous listener callback for an event type."""
        with self._lock:
            if event_type not in self._sync_handlers:
                self._sync_handlers[event_type] = []
            self._sync_handlers[event_type].append(handler)

    def publish(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Publish a structured event across all subsystems.
        Appends to ring-buffer history and broadcasts to all active streaming queues.
        """
        payload = data or {}
        event = {
            "id": f"evt_{uuid.uuid4().hex[:12]}",
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }

        with self._lock:
            self._history.append(event)
            if len(self._history) > self.max_history:
                self._history.pop(0)

            # Fire synchronous handlers
            handlers = self._sync_handlers.get(event_type, []) + self._sync_handlers.get("*", [])
            for h in handlers:
                try:
                    h(event)
                except Exception as e:
                    logger.warning(f"Error in sync event handler for '{event_type}': {e}")

            # Enqueue to active async subscriber queues
            stale_queues = []
            for q in self._subscribers:
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    stale_queues.append(q)
                except Exception:
                    stale_queues.append(q)

            for sq in stale_queues:
                if sq in self._subscribers:
                    self._subscribers.remove(sq)

        logger.debug(f"[EventService] Published {event_type} ({event['id']})")
        return event

    def get_history(self, limit: int = 50, event_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """Retrieve recent events from the in-memory ring-buffer."""
        with self._lock:
            if event_type:
                filtered = [e for e in self._history if e["type"] == event_type]
                return filtered[-limit:]
            return self._history[-limit:]

    async def stream_events(self) -> AsyncIterator[Dict[str, Any]]:
        """Yield real-time events for Server-Sent Events (SSE) connections."""
        q = asyncio.Queue(maxsize=100)
        with self._lock:
            self._subscribers.append(q)

        try:
            while True:
                event = await q.get()
                yield event
        finally:
            with self._lock:
                if q in self._subscribers:
                    self._subscribers.remove(q)


event_service = EventService()

