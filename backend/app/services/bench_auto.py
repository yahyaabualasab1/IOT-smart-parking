"""Opt-in continuous P1 demo. Only for physically unloaded, unobstructed servo shafts."""
import asyncio
from datetime import datetime
from functools import partial
import logging
from threading import Event
from time import monotonic
from uuid import uuid4

import anyio
import cv2
import httpx
import numpy as np
from dotenv import dotenv_values

from app.config import CAMERA_IDS
from app.services.anpr import CaptureContext
from app.services.camera import validate_jpeg
from app.services.errors import ParkingError
from app.services.parking import utcnow
from app.services.plate_image import plate_crops
from app.time import as_utc
from bench_cycle import ENV, check_board, cycle, require
from camera_bridge import snapshot

log = logging.getLogger(__name__)


class LocalAPI:
    """Call the authenticated routes on this app, without sending credentials over a socket."""
    def __init__(self, client):
        self.client = client

    def get(self, path, **kwargs):
        return anyio.from_thread.run(partial(self.client.get, path, **kwargs))

    def post(self, path, **kwargs):
        return anyio.from_thread.run(partial(self.client.post, path, **kwargs))


def next_lane(view, max_age):
    space = next(s for s in view["spaces"] if s["id"] == "P1")
    if space["available"]:
        return "entrance", None
    session = space["session"]
    if (session and session["status"] == "ACTIVE" and space["sensor_status"] == "EMPTY"
            and space["operational_status"] == "ACTIVE" and space["last_seen_at"]
            and 0 <= (utcnow() - as_utc(datetime.fromisoformat(space["last_seen_at"]))).total_seconds() <= max_age
            and any(d["id"] == "park-01" and d["state"] == "online" for d in view["devices"])):
        return "exit", session
    return None, None


def scene(frame):
    gray = cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_GRAYSCALE)
    if gray is None or gray.std() < 6 or not 5 < gray.mean() < 250:
        return None
    return cv2.resize(gray, (64, 48), interpolation=cv2.INTER_AREA)


def removed(frame, result, original):
    # Detect removal of the demo card, never interpret this as real vehicle clearance.
    if not frame or not result or result.status != "NO_MATCH" or plate_crops(frame):
        return False
    current = scene(frame)
    return (current is not None and original is not None
            and np.mean(cv2.absdiff(current, original) > 35) > 0.045)


class BenchAuto:
    def __init__(self, app, config):
        self.app = app
        self.config = config
        self.settings = app.state.settings
        self.reader = app.state.real_anpr
        require(config.unloaded_demo and self.settings.environment == "development"
                and self.reader is not None and self.settings.mqtt_enabled, "Physical demo profile required")
        private = dotenv_values(ENV)
        self.admin = {"Authorization": "Bearer " + private["PARKING_DEV_ADMIN_TOKEN"]}
        self.tokens = {d: private["PARKING_CAMERA_" + d.upper() + "_TOKEN"] for d in CAMERA_IDS}
        self.stopping = Event()
        self.status = "starting"
        self.readings = 0

    async def run(self):
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                         base_url="http://127.0.0.1", trust_env=False) as client:
                await anyio.to_thread.run_sync(self.watch, LocalAPI(client))
        except Exception as exc:
            self.status = "paused_check_session"
            log.error("Unloaded demo paused (%s). Inspect session and controller.", type(exc).__name__)

    async def stop(self):
        self.stopping.set()
        await self.task

    def sample(self, camera, direction):
        try:
            frame = snapshot(camera, getattr(self.config, direction), self.settings.camera_max_bytes)
            if not frame:
                return None, None
            validate_jpeg(frame, self.settings)
            context = CaptureContext(str(uuid4()), CAMERA_IDS[direction], utcnow())
            result = self.reader.recognize(frame, context)
            self.readings += 1
            return frame, result
        except (httpx.HTTPError, ParkingError, OSError):
            return None, None

    def wait_removal(self, camera, direction, opening):
        self.status = direction + "_waiting_for_removal"
        earliest = monotonic() + 5
        original = scene(opening)
        count, previous = 0, None
        while not self.stopping.wait(0.45):
            frame, result = self.sample(camera, direction)
            if frame != previous and removed(frame, result, original):
                count += 1
            else:
                count = 0
            previous = frame
            if count >= 3 and monotonic() >= earliest and not self.stopping.is_set():
                self.status = direction + "_simulating_passage"
                return
        raise RuntimeError("Stopped during demo")

    def watch(self, api):
        last = None
        with httpx.Client(trust_env=False, timeout=2) as camera:
            while not self.stopping.wait(0.55):
                view = api.get("/api/v1/dashboard/overview", headers=self.admin).raise_for_status().json()
                direction, session = next_lane(view, self.settings.mqtt_sensor_timeout_seconds)
                if not direction:
                    self.status, last = "waiting_for_p1", None
                    continue
                try:
                    check_board(view, direction, "CLOSED")
                except RuntimeError:
                    self.status, last = "waiting_for_controller_or_camera", None
                    continue
                self.status = direction + "_watching"
                frame, result = self.sample(camera, direction)
                if (not result or result.status != "RECOGNIZED" or result.source != "real"
                        or not result.plate_number or (session and session["plate_number"] != result.plate_number)
                        or scene(frame) is None):
                    last = None
                    continue
                key = (direction, result.plate_number, session["id"] if session else None)
                now = monotonic()
                if last is None or last[0] != key or now - last[2] > 4 or frame in last[1]:
                    last = key, [frame], now
                    continue
                if len(last[1]) == 1:
                    last[1].append(frame)
                    continue
                if self.stopping.is_set():
                    return
                self.status = direction + "_authorizing"
                cycle(api, self.admin, self.tokens[direction], self.config.port, direction, frame,
                      key[2], unloaded=self.config.unloaded_demo, plate=key[1],
                      wait_clear=partial(self.wait_removal, camera, direction, frame))
                last = None
                self.status = "waiting_for_controller"
                self.stopping.wait(2)
