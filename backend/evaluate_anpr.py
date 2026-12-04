"""Run the bundled synthetic dataset through the real OCR engine without a database."""
import json
from pathlib import Path
from uuid import uuid4

from app.config import Settings
from app.services.anpr import CaptureContext
from app.services.parking import utcnow
from app.services.real_anpr import RealANPR


def main() -> int:
    samples = Path(__file__).resolve().parent.parent / "simulator" / "anpr_samples"
    manifest = json.loads((samples / "manifest.json").read_text(encoding="utf-8"))
    recognizer = RealANPR(Settings(environment="test", camera_anpr_mode="REAL"))
    results = []
    for case in manifest:
        capture = CaptureContext(str(uuid4()), "cam-entrance-01", utcnow())
        recognition = recognizer.recognize((samples / case["file"]).read_bytes(), capture)
        passed = recognition.plate_number == case["expected"] and recognition.status != "UNAVAILABLE"
        results.append({
            "file": case["file"], "plate_in_image": case["plate_in_image"], "expected": case["expected"],
            "recognized": recognition.plate_number, "status": recognition.status,
            "confidence": recognition.confidence, "processing_ms": recognition.processing_ms,
            "passed": passed,
        })
    print(json.dumps(results, indent=2))
    return int(any(not result["passed"] for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
