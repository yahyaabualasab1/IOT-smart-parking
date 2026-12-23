"""One supervised P1 demo with bare servo shafts. Never use with barrier arms."""
import argparse
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx
from dotenv import dotenv_values

from app.config import CAMERA_IDS, Settings
from app.services.anpr import CaptureContext
from app.services.bench_monitor import CONFIG, BenchConfig
from app.services.parking import utcnow
from app.services.real_anpr import RealANPR
from camera_bridge import DIRECTIONS, snapshot, submit

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env.mqtt"
PLATE = "ABC0123"  # Synthetic fixture only. Never accept arbitrary traffic.


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def drive(port, direction, command):
    args = [sys.executable, str(ROOT.parent / "simulator/gate_usb.py"),
            "--env-file", str(ENV), "--serial-port", port, "--direction", direction,
            "--command-id", command["id"], "--action", command["action"]]
    if command["action"] == "CLOSE":
        args.append("--clearance-confirmed")
    subprocess.run(args, check=True, timeout=22)


def wait_plate(camera, ip, direction, config, reader, deadline):
    previous = False
    while monotonic() < deadline:
        try:
            frame = snapshot(camera, ip, config.camera_max_bytes)
        except httpx.HTTPError:
            frame = None
        context = CaptureContext(str(uuid4()), CAMERA_IDS[direction], utcnow())
        result = reader.recognize(frame, context) if frame else None
        match = bool(result and result.source == "real" and result.status == "RECOGNIZED"
                     and result.plate_number == PLATE)
        if match and previous and monotonic() < deadline:
            return frame
        previous = match
        sleep(0.45)
    raise RuntimeError("Demo expired without a stable match")


def check_board(view, direction, position):
    require(view["environment"] == "development" and view["device_mode"] == "physical",
            "Physical development profile required")
    online = {d["id"] for d in view["devices"] if d["state"] == "online"}
    require({"gate-01", CAMERA_IDS[direction], "broker"} <= online, "Device not ready")
    positions = {g["id"]: g["controller_state"] for g in view["gates"] if not g["pending"]}
    expected = {"entrance": "CLOSED", "exit": "CLOSED"}
    expected[direction] = position
    require(positions == expected, "Unexpected controller state")


def cycle(api, admin, token, port, direction, frame, session_id=None, *, unloaded=False,
          plate=None, wait_clear=None):
    require(unloaded, "Clear, arm-free bench required")

    plate = plate or PLATE

    def overview():
        return api.get("/api/v1/dashboard/overview", headers=admin).raise_for_status().json()

    def move(command, action):
        require(command["gate_id"] == direction and command["action"] == action
                and command["status"] == "PENDING", "Unexpected authorization")
        drive(port, direction, command)
        for _ in range(15):
            response = api.get("/api/v1/gates/commands/" + command["id"], headers=admin)
            ack = response.raise_for_status().json()
            if ack["status"] == "ACKNOWLEDGED" and ack["gate_id"] == direction and ack["action"] == action:
                return
            sleep(0.2)
        raise RuntimeError("No matching controller acknowledgement")

    before = overview()
    check_board(before, direction, "CLOSED")
    space = next(s for s in before["spaces"] if s["id"] == "P1")
    if direction == "entrance":
        require(space["available"], "P1 not available")
    else:
        require(session_id and space["session"] and space["session"]["id"] == session_id
                and space["session"]["status"] == "ACTIVE" and space["sensor_status"] == "EMPTY",
                "Exit requires the same active session and empty P1")
    result = submit(api, frame, token, direction).raise_for_status().json()
    recog, session, opened = result["recognition"], result["session"], result["gate_command"]
    require(recog["source"] == "real" and recog["status"] == "RECOGNIZED"
            and recog["plate_number"] == plate and session and opened
            and session["space_id"] == "P1" and session["status"] == DIRECTIONS[direction]
            and (session_id is None or session["id"] == session_id)
            and opened["session_id"] == session["id"] and opened["actor"] == CAMERA_IDS[direction],
            "Camera authorization did not match")
    move(opened, "OPEN")
    print(direction, "OPEN acknowledged. Simulating vehicle transit on unloaded bench.", flush=True)
    if wait_clear is None:
        sleep(5)
    else:
        wait_clear()
    check_board(overview(), direction, "OPEN")
    route = "entry" if direction == "entrance" else "exit"
    passage = api.post(f"/api/v1/simulate/{route}/passage", headers=admin,
                       json={"session_id": session["id"], "plate_number": plate}).raise_for_status().json()
    require(passage["id"] == session["id"] and passage["status"] ==
            ("ACTIVE" if route == "entry" else "COMPLETED"), "Simulated passage rejected")
    clear = api.post(f"/api/v1/simulate/gates/{direction}/crossing-clear/{opened['id']}", headers=admin)
    close = clear.raise_for_status().json()
    require(close["idempotency_key"] == "sim-clear:" + opened["id"], "Unrelated clearance")
    move(close, "CLOSE")
    print(direction, "CLOSE acknowledged", flush=True)
    return session["id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unloaded-clear-bench", action="store_true", required=True)
    args = parser.parse_args()
    private = dotenv_values(ENV)
    require(private["PARKING_ENV"] == "development", "Development only")
    bench = BenchConfig.model_validate_json(CONFIG.read_bytes())
    require(not bench.unloaded_demo, "Continuous demo already configured. Do not start a second driver.")
    config = Settings(environment="test", camera_anpr_mode="REAL")
    reader = RealANPR(config)
    admin = {"Authorization": "Bearer " + private["PARKING_DEV_ADMIN_TOKEN"]}
    deadline = monotonic() + 600
    session_id = None
    with (httpx.Client(trust_env=False, timeout=4) as camera,
          httpx.Client(base_url="http://127.0.0.1:8001", trust_env=False, timeout=25) as api):
        for direction in ("entrance", "exit"):
            print("Waiting for", direction, "demo plate", flush=True)
            frame = wait_plate(camera, getattr(bench, direction), direction, config, reader, deadline)
            session_id = cycle(api, admin, private["PARKING_CAMERA_" + direction.upper() + "_TOKEN"],
                               bench.port, direction, frame, session_id, unloaded=args.unloaded_clear_bench)
            sleep(3)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Demo stopped ({type(error).__name__}). Check dashboard before retrying.") from None
