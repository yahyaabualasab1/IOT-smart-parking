"""One LAN camera attempt. Preview unless --submit is set."""
import argparse
import subprocess
import sys
from ipaddress import IPv4Address
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values

from app.config import Settings
from app.services.anpr import CaptureContext
from app.services.parking import utcnow
from app.services.real_anpr import RealANPR


DIRECTIONS = {"entrance": "PENDING_ENTRY", "exit": "PENDING_EXIT"}


def snapshot(client, ip, limit):
    with client.stream("GET", f"http://{ip}/capture", headers={"Connection": "close"}) as response:
        response.raise_for_status()
        if response.headers.get("content-type", "").split(";")[0].lower() != "image/jpeg":
            return None
        data = bytearray()
        for chunk in response.iter_bytes(16384):
            if len(data) + len(chunk) > limit:
                return None
            data.extend(chunk)
        if data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
            return bytes(data)
    return None


def stable_frame(fetch, recognizer, direction="entrance"):
    previous = None
    for _ in range(5):
        try:
            jpeg = fetch()
        except httpx.HTTPError:
            jpeg = None
        if not jpeg:
            print("No complete JPEG")
            previous = None
            continue
        result = recognizer.recognize(jpeg, CaptureContext(str(uuid4()), f"cam-{direction}-01", utcnow()))
        print(result.status)
        current = result.plate_number if result.status == "RECOGNIZED" else None
        if current and current == previous:
            return jpeg
        previous = current
    return None


def submit(client, jpeg, token, direction="entrance"):
    if direction not in DIRECTIONS:
        raise ValueError("Unknown camera direction")
    capture_id = str(uuid4())
    print("Capture ID", capture_id, flush=True)
    return client.post(f"/api/v1/cameras/{direction}/capture", content=jpeg, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "image/jpeg",
        "X-Camera-Id": f"cam-{direction}-01", "X-Capture-Id": capture_id,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ip", type=IPv4Address)
    parser.add_argument("--direction", choices=DIRECTIONS, default="entrance")
    parser.add_argument("--submit", action="store_true", help="Request authorization on the local demo")
    parser.add_argument("--gate-port", help="Drive the selected bench servo for this approved P1 request only")
    parser.add_argument("--env-file", type=Path, default=Path(__file__).with_name(".env.mqtt"))
    args = parser.parse_args()
    if args.gate_port and not args.submit:
        parser.error("--gate-port requires --submit")
    if not args.ip.is_private or args.ip.is_loopback or args.ip.is_reserved or args.ip.is_unspecified:
        parser.error("Use the private LAN address of the camera")
    if args.submit:
        token = dotenv_values(args.env_file).get(f"PARKING_CAMERA_{args.direction.upper()}_TOKEN")
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            parser.error("Missing or invalid camera credential")
    config = Settings(environment="test", camera_anpr_mode="REAL")
    with httpx.Client(trust_env=False, timeout=6) as camera:
        jpeg = stable_frame(lambda: snapshot(camera, args.ip, config.camera_max_bytes),
                            RealANPR(config), args.direction)
    if not jpeg:
        print("No two consecutive matching reads. Nothing submitted.")
        return 1
    if not args.submit:
        print("Matching reads. Preview only.")
        return 0
    try:
        with httpx.Client(base_url="http://127.0.0.1:8001", trust_env=False, timeout=30) as backend:
            reply = submit(backend, jpeg, token, args.direction)
            print("HTTP", reply.status_code)
            if reply.is_success:
                body = reply.json()
                print("Recognition", body["recognition"]["status"])
                if body.get("session") and body.get("gate_command"):
                    print(body["session"]["space_id"], body["session"]["status"],
                          "Logical command", body["gate_command"]["action"])
                    if args.gate_port:
                        gate = body["gate_command"]
                        if (body["session"]["space_id"] != "P1"
                                or body["session"]["status"] != DIRECTIONS[args.direction]
                                or body["recognition"]["status"] != "RECOGNIZED"
                                or gate["gate_id"] != args.direction or gate["action"] != "OPEN"
                                or gate["status"] != "PENDING"):
                            print("Unexpected authorization. USB gate not requested.")
                            return 1
                        bridge = Path(__file__).resolve().parents[1] / "simulator" / "gate_usb.py"
                        return subprocess.run([sys.executable, str(bridge), "--serial-port", args.gate_port,
                                               "--env-file", str(args.env_file), "--command-id", gate["id"],
                                               "--direction", args.direction, "--action", "OPEN"], check=False).returncode
                    return 0
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        print("Unknown outcome. Check the dashboard before retrying.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
