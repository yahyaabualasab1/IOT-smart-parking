import asyncio
import logging

from app.services.gates import GateService
from app.services.parking import ParkingService

logger = logging.getLogger(__name__)


class TimeoutWorker:
    """One sequential sweep task per app; DB locking makes multiple processes safe."""
    def __init__(self, session_factory, settings):
        self.session_factory = session_factory
        self.settings = settings
        self.task = None
        self.stop_event = None

    def sweep(self):
        for service, method in ((ParkingService, "expire_pending_entries"), (GateService, "expire_commands")):
            try:
                with self.session_factory() as db:
                    getattr(service(db, self.settings), method)()
            except Exception:
                logger.exception("Background %s failed; will retry on next interval", method)

    async def start(self):
        if self.task is not None and not self.task.done():
            return
        self.stop_event = asyncio.Event()
        self.task = asyncio.create_task(self._run(), name="parking-timeout-worker")

    async def _run(self):
        while not self.stop_event.is_set():
            await asyncio.to_thread(self.sweep)
            try:
                await asyncio.wait_for(self.stop_event.wait(), self.settings.timeout_check_interval_seconds)
            except TimeoutError:
                pass

    async def stop(self):
        if self.task is not None:
            self.stop_event.set()
            # Drain the running DB transaction; cancelling to_thread cannot stop it.
            await self.task
            self.task = None
