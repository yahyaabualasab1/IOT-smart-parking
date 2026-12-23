import asyncio
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db.database import get_db
from app.schemas.dashboard import DashboardOverview
from app.security import READ_ROLES, Principal, authenticate_token, read_access
from app.services.dashboard import overview
from app.services.errors import ParkingError


router = APIRouter(prefix="/api/v1/dashboard", tags=["Dashboard"])


@router.get("/overview", response_model=DashboardOverview)
def read_overview(request: Request, response: Response, db: Session = Depends(get_db),
                  principal: Principal = Depends(read_access)):
    response.headers["Cache-Control"] = "no-store"
    return overview(db, request.app.state.mqtt_bridge, request.app.state.settings, principal.role, request.app.state.bench_monitor)


def _origin_allowed(socket: WebSocket) -> bool:
    origin = socket.headers.get("origin")
    if origin is None or origin in socket.app.state.settings.frontend_origins:
        return True
    try:
        url = urlsplit(origin)
    except ValueError:
        return False
    return url.scheme in ("http", "https") and url.netloc == socket.headers.get("host")


@router.websocket("/live")
async def dashboard_live(socket: WebSocket):
    if not _origin_allowed(socket):
        await socket.close(code=1008)
        return
    await socket.accept()
    try:
        try:
            message = await asyncio.wait_for(socket.receive_json(), timeout=5)
            token = message.get("token") if isinstance(message, dict) else None
            principal = authenticate_token(socket.app.state.settings, token if isinstance(token, str) else "")
        except (TimeoutError, ValueError, KeyError, ParkingError):
            await socket.close(code=4401)
            return
        if principal.role not in READ_ROLES:
            await socket.close(code=4403)
            return
        def snapshot():
            state = socket.app.state
            with state.session_factory() as db:
                return overview(db, state.mqtt_bridge, state.settings, principal.role, state.bench_monitor).model_dump_json()

        previous = await run_in_threadpool(snapshot)
        await socket.send_json({"type": "ready"})
        while True:
            try:
                frame = await asyncio.wait_for(socket.receive(), timeout=1)
            except TimeoutError:
                view = await run_in_threadpool(snapshot)
                if view != previous:
                    previous = view
                    await socket.send_json({"type": "refresh"})
            else:
                if frame["type"] == "websocket.disconnect":
                    return
                await socket.close(code=1008)
                return
    except (WebSocketDisconnect, OSError):
        return
