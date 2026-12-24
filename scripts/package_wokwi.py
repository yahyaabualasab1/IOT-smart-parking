"""Verify and bundle the two standalone Wokwi projects for a classroom demo."""

import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]


def package(destination: Path) -> None:
    page = (ROOT / "docs/Wokwi.html").read_text(encoding="utf-8")
    data, _ = json.JSONDecoder().raw_decode(page.split("const data=", 1)[1])
    files = {"Wokwi.html": page}
    for device in ("park", "gate"):
        source = ROOT / "firmware" / f"esp32-{device}"
        code = (source / "sketch.ino").read_text(encoding="utf-8")
        diagram = json.loads((source / "diagram.json").read_text(encoding="utf-8"))
        key = device[0]
        demo = json.loads(data[key + "d"])
        if code.strip() != data[key + "s"].strip() or diagram != json.loads(data[key + "o"]):
            raise ValueError(f"Refresh the {device} sources in Wokwi.html before packaging")
        if [wire[:2] for wire in demo["connections"]] != [wire[:2] for wire in diagram["connections"]]:
            raise ValueError(f"{device} presentation wiring differs from the project")
        original = {p["id"]: p["type"] for p in diagram["parts"]}
        shown = {p["id"]: p["type"] for p in demo["parts"] if p["type"] != "wokwi-text"}
        if shown != original:
            raise ValueError(f"Unexpected component change in {device}")
        if device == "park":
            distances = {p["id"]: p["attrs"]["distance"] for p in demo["parts"]
                         if p["type"] == "wokwi-hc-sr04"}
            if distances != {f"sensor{i}": "30" for i in range(1, 5)}:
                raise ValueError("Start with all four spaces empty at 30 cm")
        files[f"{device.upper()}/sketch.ino"] = code
        files[f"{device.upper()}/diagram.json"] = data[key + "d"]
    files["GATE/libraries.txt"] = "ESP32Servo\n"
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    with ZipFile(destination) as archive:
        if archive.testzip() or set(archive.namelist()) != set(files):
            raise ValueError("Invalid demo archive")
    print(f"Validated PARK and GATE, wrote {len(files)} files to {destination}")


if __name__ == "__main__":
    package(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "Smart-Parking-Wokwi.zip")
