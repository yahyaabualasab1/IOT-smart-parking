"""Upload a local JPEG using the ESP32-CAM HTTP contract."""
import argparse
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def print_response(payload: bytes, token: str) -> None:
    body = payload.decode("utf-8", errors="replace").replace(token, "[redacted]")
    print(body)
    try:
        result = json.loads(body)
    except ValueError:
        return
    recognition = result.get("recognition") if isinstance(result, dict) else None
    if not isinstance(recognition, dict):
        return
    confidence = recognition.get("confidence")
    score = f"{confidence:.3f}" if confidence is not None else "-"
    duration = recognition.get("processing_ms")
    timing = f", {duration} ms" if duration is not None else ""
    print(f"Plate: {recognition.get('plate_number') or '-'} | confidence: {score} | "
          f"{recognition['status']} ({recognition['source']}{timing})", file=sys.stderr)
    session = result.get("session")
    if session:
        print(f"Authorization: approved | parking space: {session['space_id']}", file=sys.stderr)
    elif failure := result.get("authorization_error"):
        print(f"Authorization: denied ({failure['code']})", file=sys.stderr)
    else:
        print("Authorization: skipped", file=sys.stderr)
    if command := result.get("gate_command"):
        print(f"Logical gate command: {command['gate_id']} {command['action']} "
              f"({command['status']}, {command['id']})", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("direction", choices=["entrance", "exit"])
    parser.add_argument("image", type=Path)
    parser.add_argument("--backend-url", help="Server base URL")
    parser.add_argument("--env-file", type=Path, help="Read simulator settings from a private dotenv file")
    parser.add_argument("--mock-plate", help="Development MOCK input; omit for REAL image recognition")
    parser.add_argument("--capture-id", type=UUID, help="Reuse this request UUID after a connection error")
    args = parser.parse_args()

    file_settings = {}
    if args.env_file is not None:
        if not args.env_file.is_file():
            parser.error("the requested dotenv file does not exist")
        from dotenv import dotenv_values
        file_settings = dotenv_values(args.env_file)

    url = args.backend_url or os.getenv("PARKING_CAMERA_BACKEND_URL") or file_settings.get(
        "PARKING_CAMERA_BACKEND_URL",
    ) or "http://127.0.0.1:8000"
    try:
        parts = urlsplit(url)
        if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None
                or parts.query or parts.fragment):
            raise ValueError
    except ValueError:
        parser.error("use an HTTP(S) base URL without credentials, query or fragment")

    token_key = f"PARKING_CAMERA_{args.direction.upper()}_TOKEN"
    token = os.getenv(token_key) or file_settings.get(token_key)
    if not token or not 32 <= len(token) <= 1024 or not token.isascii() or not token.isprintable() or " " in token:
        parser.error(f"set {token_key} to the camera bearer token")

    try:
        jpeg = args.image.read_bytes()
    except OSError:
        parser.error("could not read the requested JPEG file")

    capture_id = str(args.capture_id or uuid4())
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "image/jpeg",
        "X-Camera-Id": f"cam-{args.direction}-01",
        "X-Capture-Id": capture_id,
    }
    if args.mock_plate is not None:
        if len(args.mock_plate) > 64 or not args.mock_plate.isascii() or not args.mock_plate.isprintable():
            parser.error("mock plate must be at most 64 printable ASCII characters")
        headers["X-Mock-Plate"] = args.mock_plate
    request = Request(f"{url.rstrip('/')}/api/v1/cameras/{args.direction}/capture",
                      data=jpeg, headers=headers, method="POST")
    print(f"Request capture ID: {capture_id}", file=sys.stderr)
    try:
        with build_opener(NoRedirect).open(request, timeout=30) as response:
            print_response(response.read(), token)
    except HTTPError as error:
        with error:
            print_response(error.read(), token)
        print(f"Backend returned HTTP {error.code}", file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError):
        print("Could not connect to the backend or read its response.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
