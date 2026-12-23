
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.cameras import router as cameras_router
from app.api.dashboard import router as dashboard_router
from app.api.mqtt import router as mqtt_router
from app.api.parking import router as parking_router
from app.api.vehicles import router as vehicles_router
from app.api.sessions import router as sessions_router
from app.api.workflows import entry_router, exit_router, parking_router as operations_router
from app.api.simulation import router as simulation_router
from app.api.errors import register_error_handlers
from app.config import Settings
from app.api.hardening import admin_router, auth_router, gate_router
from app.db.database import SessionLocal
from app.security import read_access
from app.services.mqtt_bridge import MqttBridge
from app.services.real_anpr import RealANPR
from app.services.worker import TimeoutWorker
from app.services.bench_monitor import start_monitor


def create_app(settings: Settings | None = None, session_factory=SessionLocal):
    use_local_monitor = settings is None and session_factory is SessionLocal
    settings = settings if settings is not None else Settings.from_env()
    worker = TimeoutWorker(session_factory, settings)
    mqtt_bridge = MqttBridge(settings, session_factory) if settings.mqtt_enabled else None

    @asynccontextmanager
    async def lifespan(app):
        try:
            if settings.timeout_worker_enabled:
                await worker.start()
            if mqtt_bridge is not None:
                await mqtt_bridge.start()
            app.state.bench_monitor = start_monitor(settings) if use_local_monitor else None
            monitor = app.state.bench_monitor
            if monitor is not None and monitor.config.unloaded_demo:
                import asyncio
                from app.services.bench_auto import BenchAuto
                monitor.automation = BenchAuto(app, monitor.config)
                monitor.automation.task = asyncio.create_task(monitor.automation.run())
            yield
        finally:
            try:
                if app.state.bench_monitor is not None:
                    await app.state.bench_monitor.stop()
                if mqtt_bridge is not None:
                    await mqtt_bridge.stop()
            finally:
                await worker.stop()

    app = FastAPI(
        title="Smart Parking Management System",
        description="IoT-based Smart Parking Management API",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.bench_monitor = None
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.timeout_worker = worker
    app.state.mqtt_bridge = mqtt_bridge
    app.state.real_anpr = RealANPR(settings) if settings.anpr_mode == "REAL" else None
    register_error_handlers(app)
    if settings.frontend_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.frontend_origins),
                           allow_methods=["GET"], allow_headers=["Authorization"])
    app.include_router(parking_router)
    app.include_router(vehicles_router, dependencies=[Depends(read_access)])
    app.include_router(sessions_router, dependencies=[Depends(read_access)])
    app.include_router(entry_router)
    app.include_router(exit_router)
    app.include_router(operations_router)
    app.include_router(admin_router)
    app.include_router(auth_router)
    app.include_router(gate_router)
    app.include_router(cameras_router)
    app.include_router(mqtt_router)
    app.include_router(dashboard_router)
    if app.state.settings.environment == "development":
        app.include_router(simulation_router)
    app.get("/")(home)
    app.get("/health")(health_check)
    return app


def home():
    return {
        "message": "Welcome to Smart Parking Management System"
    }

def health_check():
    return {
        "status": "healthy",
        "service": "smart-parking-backend",
        "version": "1.0.0"
    }


app = create_app()
