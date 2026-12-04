"""Run the real dashboard lifecycle on throwaway loopback services."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
from secrets import token_urlsafe
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
from urllib.request import urlopen

from dotenv import set_key
from pydantic import SecretStr
import uvicorn


PROJECT = Path(__file__).resolve().parents[1]
BACKEND, SIMULATOR = PROJECT / "backend", PROJECT / "simulator"
sys.path[:0] = [str(BACKEND), str(SIMULATOR)]


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_http(url):
    deadline = monotonic() + 25
    while monotonic() < deadline:
        try:
            with urlopen(url, timeout=1):
                return
        except OSError:
            sleep(0.15)
    raise RuntimeError(f"Service did not start at {url}")


def terminate(process):
    if process is not None and process.poll() is None:
        process.terminate()
        process.wait(timeout=6)


def validation(frontend: Path, mosquitto: Path):
    from prepare_mqtt_demo import provision
    from run_dev import load_development_environment

    with TemporaryDirectory(prefix="parking-phase6-") as directory:
        work = Path(directory)
        mqtt_port, api_port, ui_port = free_port(), free_port(), free_port()
        api_url, ui_url = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{ui_port}"
        config, profile = provision(work, mqtt_port, str(mosquitto.with_name("mosquitto_passwd.exe")))
        set_key(str(profile), "PARKING_DATABASE_URL", "sqlite:///" + (work / "demo.db").as_posix())
        set_key(str(profile), "PARKING_HOURLY_RATE", "12.00")
        load_development_environment(profile)
        for command in (("-m", "alembic", "upgrade", "head"), ("seed.py",)):
            subprocess.run([sys.executable, *command], cwd=BACKEND, check=True)

        from app.config import Role, Settings
        from app.db.database import engine
        from app.main import create_app
        from gate_sim import GateSimulator
        from park_sim import ParkSimulator

        settings = Settings.from_env()
        park = ParkSimulator("127.0.0.1", mqtt_port, os.environ["PARKING_MQTT_PARK_PASSWORD"],
                             initial="EMPTY", log=lambda _: None)
        gate = GateSimulator("127.0.0.1", mqtt_port, os.environ["PARKING_MQTT_GATE_PASSWORD"], log=lambda _: None)
        broker = ui = worker = server = server_thread = None
        control = work / "control.txt"
        control.write_text("", encoding="ascii")
        stopped = Event()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        def start_backend(configured):
            nonlocal server, server_thread
            server = uvicorn.Server(uvicorn.Config(create_app(configured), host="127.0.0.1",
                                                   port=api_port, log_level="warning"))
            server_thread = Thread(target=server.run, daemon=True)
            server_thread.start()
            wait_http(api_url + "/health")

        def stop_backend():
            if server_thread and server_thread.is_alive():
                server.should_exit = True
                server_thread.join(10)
                if server_thread.is_alive():
                    raise RuntimeError("Validation backend did not stop")

        def handle_control():
            previous = ""
            while not stopped.wait(0.1):
                action = control.read_text(encoding="ascii").strip()
                if not action or action == previous:
                    continue
                previous = action
                if action == "ROTATE_ADMIN":
                    digest = SecretStr(sha256(token_urlsafe(40).encode()).hexdigest())
                    principals = tuple(p.model_copy(update={"token_sha256": digest}) if p.role == Role.ADMIN else p
                                       for p in settings.auth_principals)
                    stop_backend()
                    start_backend(settings.model_copy(update={"auth_principals": principals}))
                else:
                    park.set_sensor(*action.split())

        try:
            broker = subprocess.Popen([str(mosquitto), "-c", str(config)], creationflags=flags,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            start_backend(settings)
            park.start()
            gate.start()
            worker = Thread(target=handle_control, daemon=True)
            worker.start()

            ui = subprocess.Popen(["node", str(frontend / "node_modules/vite/bin/vite.js"), "preview",
                                   "--host", "127.0.0.1", "--port", str(ui_port), "--strictPort"],
                                  cwd=frontend,
                                  env={**os.environ, "VITE_DEV_PROXY_TARGET": api_url},
                                  creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wait_http(ui_url)
            env = {
                **os.environ,
                "P6_BROWSER_UI": ui_url,
                "P6_BROWSER_API": api_url,
                "P6_BROWSER_CONTROL": str(control),
                "P6_BROWSER_PROFILE": str(profile),
                "P6_BROWSER_PYTHON": sys.executable,
                "P6_BROWSER_SIMULATOR": str(SIMULATOR),
            }
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs"))], env=env, timeout=120, check=True)
        finally:
            stopped.set()
            if worker:
                worker.join(12)
            terminate(ui)
            gate.stop()
            park.stop()
            stop_backend()
            engine.dispose()
            terminate(broker)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", type=Path, default=PROJECT / "frontend",
                        help="An installed and built frontend; may be a clean copy")
    parser.add_argument("--mosquitto", type=Path, default=Path("C:/Program Files/mosquitto/mosquitto.exe"))
    args = parser.parse_args()
    if not (args.frontend / "dist/index.html").is_file():
        parser.error("Build the frontend first")
    if not args.mosquitto.is_file():
        parser.error("Native Mosquitto executable was not found")
    if not os.getenv("P6_CHROMIUM") or not os.getenv("P6_PUPPETEER"):
        parser.error("Set P6_CHROMIUM to Edge/Chrome and P6_PUPPETEER to the puppeteer-core package directory")
    validation(args.frontend.resolve(), args.mosquitto.resolve())


if __name__ == "__main__":
    main()
