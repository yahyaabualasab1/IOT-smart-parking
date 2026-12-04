"""Local OpenCV and CPU OCR implementation of the camera recognition interface."""
import logging
from pathlib import Path
import re
from threading import Lock
from time import perf_counter

from app.config import Settings
from app.models.vehicle import normalize_plate
from app.schemas.camera import RecognitionResult
from app.services.anpr import CaptureContext
from app.services.parking import utcnow


logger = logging.getLogger(__name__)


class RapidOCRReader:
    def __init__(self):
        self._engine = None
        self._lock = Lock()

    def _load_engine(self):
        import rapidocr

        bundled_model = Path(rapidocr.__file__).with_name("models") / "PP-OCRv6_rec_small.onnx"
        if not bundled_model.is_file():
            raise RuntimeError("Bundled RapidOCR recognition model is missing")
        return rapidocr.RapidOCR(params={
            "Global.use_det": False,
            "Global.use_cls": False,
            "Global.log_level": "warning",
            "Rec.engine_type": rapidocr.EngineType.ONNXRUNTIME,
            "Rec.model_path": str(bundled_model),
            "EngineConfig.onnxruntime.intra_op_num_threads": 2,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        })

    def read(self, crops) -> list[tuple[str, float]]:
        if not crops:
            return []
        with self._lock:
            if self._engine is None:
                self._engine = self._load_engine()
            readings = []
            for crop in crops:
                output = self._engine(crop, use_det=False, use_cls=False, use_rec=True)
                if output.txts and output.scores:
                    readings.extend(zip(output.txts, output.scores))
            return readings


class RealANPR:
    def __init__(self, settings: Settings, reader: RapidOCRReader | None = None):
        self.reader = reader if reader is not None else RapidOCRReader()
        self.minimum = settings.camera_anpr_min_confidence
        self.characters = set(settings.camera_anpr_characters)
        self.pattern = re.compile(settings.camera_anpr_plate_pattern, re.ASCII)

    def _select(self, readings):
        matches = {}
        for text, score in readings:
            if not text.isascii() or not 0 <= score <= 1:
                continue
            try:
                plate = normalize_plate(text)
            except ValueError:
                continue
            if set(plate) <= self.characters and self.pattern.fullmatch(plate):
                matches[plate] = max(matches.get(plate, 0), float(score))
        if not matches:
            return "NO_MATCH", None, max((float(score) for _, score in readings if 0 <= score <= 1), default=None)
        accepted = [plate for plate, score in matches.items() if score >= self.minimum]
        if len(accepted) > 1:
            return "AMBIGUOUS", None, max(matches.values())
        if not accepted:
            return "LOW_CONFIDENCE", None, max(matches.values())
        plate = accepted[0]
        return "RECOGNIZED", plate, matches[plate]

    def recognize(self, jpeg: bytes, capture: CaptureContext) -> RecognitionResult:
        started = perf_counter()
        try:
            from app.services.plate_image import plate_crops

            readings = self.reader.read(plate_crops(jpeg))
            status, plate, confidence = self._select(readings)
        except Exception as error:
            # External decoder/model errors fail closed. Logs exclude images and plate data.
            logger.warning("ANPR pipeline unavailable (%s)", type(error).__name__)
            status, plate, confidence = "UNAVAILABLE", None, None
        return RecognitionResult(
            capture_id=capture.capture_id, camera_id=capture.camera_id,
            status=status, source="real", plate_number=plate, confidence=confidence,
            processing_ms=round((perf_counter() - started) * 1000, 2), timestamp=utcnow(),
        )
