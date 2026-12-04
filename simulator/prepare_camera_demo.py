"""Create a private camera demo configuration and a synthetic JPEG."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_urlsafe
from tempfile import gettempdir

def prepare(mode: str = "mock"):
    config = Path(".env.camera-real" if mode == "real" else ".env.camera")
    database = "smart_parking_anpr_dev.db" if mode == "real" else "smart_parking_camera_dev.db"
    write_profile(config, database, mode)
    if mode == "mock":
        from PIL import Image

        Image.new("RGB", (320, 240), "gray").save(Path(gettempdir()) / "parking-demo.jpg")


def write_profile(config: Path, database: str, mode: str, extra: dict | None = None):
    if config.exists():
        return
    values = {
        "PARKING_ENV": "development",
        "PARKING_DATABASE_URL": f"sqlite:///./{database}",
        "PARKING_CAMERA_ANPR_MODE": mode.upper(),
        "PARKING_DASHBOARD_DEVICE_MODE": "simulated",
        **(extra or {}),
    }
    principals = []
    for name in ("admin", "operator", "device", "viewer", "entrance", "exit"):
        token = token_urlsafe(48)
        camera = name in ("entrance", "exit")
        token_prefix = "PARKING_CAMERA" if camera else "PARKING_DEV"
        values[f"{token_prefix}_{name.upper()}_TOKEN"] = token
        principals.append({
            "name": f"cam-{name}-01" if camera else f"camera-demo-{name}",
            "role": "camera" if camera else name,
            "token_sha256": sha256(token.encode()).hexdigest(),
        })
    values["PARKING_AUTH_PRINCIPALS"] = json.dumps(principals)
    with config.open("x", encoding="utf-8") as out:
        for name, value in values.items():
            out.write(f"{name}='{value}'\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["mock", "real"], default="mock")
    prepare(parser.parse_args().mode)
