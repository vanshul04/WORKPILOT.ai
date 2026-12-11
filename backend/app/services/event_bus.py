"""In-process pub/sub event bus for live Server-Sent Events (SSE) workflow updates."""

import asyncio
from collections import defaultdict
from threading import Lock
from typing import Any
from uuid import UUID


class WorkflowEventBus:
    """Thread-safe event bus notifying async SSE listeners of workflow state transitions."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._subscribers: dict[UUID, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = (
            defaultdict(list)
        )

    def subscribe(self, run_id: UUID) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]:
        """Register an asyncio queue for a run_id."""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        with self._lock:
            self._subscribers[run_id].append((loop, queue))
        return loop, queue

    def unsubscribe(self, run_id: UUID, subscriber: tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]) -> None:
        """Remove a subscriber queue on SSE disconnect."""
        with self._lock:
            subs = self._subscribers.get(run_id)
            if subs and subscriber in subs:
                subs.remove(subscriber)
            if subs == []:
                self._subscribers.pop(run_id, None)

    def publish(self, run_id: UUID, event: dict[str, Any]) -> None:
        """Broadcast a sanitized workflow event to all active SSE subscribers for run_id."""
        with self._lock:
            subs = list(self._subscribers.get(run_id, []))
        for loop, queue in subs:
            if not loop.is_closed():
                loop.call_soon_threadsafe(queue.put_nowait, event)


_EVENT_BUS = WorkflowEventBus()


def get_event_bus() -> WorkflowEventBus:
    """Return the singleton WorkflowEventBus instance."""
    return _EVENT_BUS
