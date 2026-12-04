"""Provision a loopback-only Mosquitto profile with private demo credentials."""
import argparse
from pathlib import Path
from secrets import token_urlsafe
from shutil import which
import subprocess
from tempfile import TemporaryDirectory

from prepare_camera_demo import write_profile


ACL = Path(__file__).resolve().parents[1] / "mqtt" / "parking.acl"


def provision(folder: Path, port: int, passwd_exe: str) -> tuple[Path, Path]:
    private = folder / ".mqtt-dev"
    config = private / "mosquitto.conf"
    profile = folder / ".env.mqtt"
    if config.is_file() and profile.is_file():
        if f"listener {port} 127.0.0.1" not in config.read_text(encoding="utf-8").splitlines():
            raise ValueError("Existing demo profile uses another port; choose a different demo directory")
        return config, profile
    if private.exists() or profile.exists():
        raise ValueError("Incomplete MQTT demo profile; choose a different demo directory")

    users = {name: token_urlsafe(32) for name in ("parking-backend", "park-01", "gate-01")}
    with TemporaryDirectory(prefix="parking-mqtt-passwords-") as scratch:
        passwords = Path(scratch) / "passwords"
        passwords.write_text("".join(f"{name}:{secret}\n" for name, secret in users.items()), encoding="ascii")
        subprocess.run([passwd_exe, "-U", str(passwords)], check=True, capture_output=True)
        hashes = passwords.read_bytes()
        if any(secret.encode() in hashes for secret in users.values()):
            raise ValueError("Password hashing did not finish")
    private.mkdir()
    (private / "passwords").write_bytes(hashes)
    (private / "parking.acl").write_bytes(ACL.read_bytes())
    config.write_text(
        f"listener {port} 127.0.0.1\nallow_anonymous false\n"
        f"password_file {(private / 'passwords').resolve().as_posix()}\n"
        f"acl_file {(private / 'parking.acl').resolve().as_posix()}\n"
        "persistence false\n",
        encoding="ascii",
    )
    write_profile(profile, "smart_parking_mqtt_dev.db", "real", {
        "PARKING_MQTT_ENABLED": "true",
        "PARKING_MQTT_HOST": "127.0.0.1",
        "PARKING_MQTT_PORT": str(port),
        "PARKING_MQTT_USERNAME": "parking-backend",
        "PARKING_MQTT_PASSWORD": users["parking-backend"],
        "PARKING_MQTT_PARK_PASSWORD": users["park-01"],
        "PARKING_MQTT_GATE_PASSWORD": users["gate-01"],
    })
    return config, profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--passwd-exe", default=which("mosquitto_passwd") or
                        "C:/Program Files/mosquitto/mosquitto_passwd.exe")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Choose a valid TCP port")
    try:
        provision(Path.cwd(), args.port, args.passwd_exe)
    except (OSError, ValueError, subprocess.CalledProcessError):
        parser.exit(1, "Could not provision MQTT. Check Mosquitto, port selection, and the demo profile files.\n")
    print("Ready: .mqtt-dev/mosquitto.conf and .env.mqtt")


if __name__ == "__main__":
    main()
