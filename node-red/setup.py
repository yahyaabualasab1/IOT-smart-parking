"""Provision a dedicated observer without replacing existing Mosquitto users."""
from pathlib import Path
import shutil
import subprocess
import secrets
import tempfile
import os

ROOT = Path(__file__).resolve().parent.parent
broker = ROOT / "backend/.mqtt-dev"
user = "node-red-p1"
rule = "topic read parking/v1/spaces/P1/telemetry"
exe = Path("C:/Program Files/mosquitto/mosquitto_passwd.exe")
acl, passwords = broker / "parking.acl", broker / "passwords"
secret = broker / "observer.key"
backup = broker / "pre-observer"
assert "listener 18883 127.0.0.1" in (broker/"mosquitto.conf").read_text().splitlines()
original = {f: f.read_bytes() for f in (acl, passwords)}
known = any(line.startswith(user + ":") for line in passwords.read_text().splitlines())
entry = "user " + user + "\n" + rule
if known and secret.exists() and acl.read_text().strip().endswith(entry):
    print("Observer already provisioned.")
    raise SystemExit
if known or secret.exists() or user in acl.read_text() or backup.exists():
    raise SystemExit("Conflicting profile. Inspect before provisioning.")
with tempfile.TemporaryDirectory(dir=broker) as tmp:
    path = Path(tmp)
    key = secrets.token_urlsafe(40)
    new = path / "add"
    new.write_text(user + ":" + key + "\n", encoding="ascii")
    subprocess.run([exe, "-U", new], capture_output=True, check=True)
    hashed = new.read_bytes()
    if key.encode() in hashed or not hashed.startswith((user + ":").encode()):
        raise SystemExit("Unexpected password format")
    (path/secret.name).write_text(key,encoding="ascii")
    (path/acl.name).write_bytes(original[acl]+b"\n\n"+entry.encode()+b"\n")
    (path/passwords.name).write_bytes(original[passwords].rstrip(b"\r\n")+b"\n"+hashed)
    if any(f.read_bytes()!=v for f,v in original.items()):
        raise SystemExit("Profile changed")
    backup.mkdir()
    for f in original:
        shutil.copy2(f,backup/f.name)
    for f in (secret,acl,passwords):
        os.replace(path/f.name, f)
print("P1 observer added. Restart the local demo broker once when idle.")
