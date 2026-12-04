"""Generate reproducible, fictional JPEG scenes for evaluating real OCR."""
import json
from pathlib import Path

import cv2
import numpy as np


SAMPLES = Path(__file__).with_name("anpr_samples")
CASES = [
    ("frontal", "AB1234", "AB1234", "Clear, frontal white plate"),
    ("alternate", "73K5291", "73K5291", "Different text on a pale yellow plate"),
    ("angled", "ZX4821", "ZX4821", "Perspective skew"),
    ("low_light", "MN7256", "MN7256", "Reduced exposure and slight sensor noise"),
    ("blurred", "CF6920", "CF6920", "Moderate motion blur"),
    ("unreadable", "QP5826", None, "Severe blur, expected rejection"),
    ("no_plate", None, None, "Vehicle scene with an empty plate position"),
]


def scene(name, plate):
    image = np.full((480, 800, 3), (39, 43, 48), dtype=np.uint8)
    cv2.ellipse(image, (400, 280), (354, 145), 0, 0, 360, (70, 74, 80), -1)
    cv2.ellipse(image, (400, 405), (358, 63), 0, 0, 360, (24, 26, 30), -1)
    cv2.ellipse(image, (100, 276), (41, 23), -15, 0, 360, (19, 48, 153), -1)
    cv2.ellipse(image, (700, 276), (41, 23), 15, 0, 360, (19, 48, 153), -1)

    if plate is not None:
        width, height = 310, 86
        background = (182, 231, 246) if name == "alternate" else (234, 237, 239)
        label = np.full((height, width, 3), background, dtype=np.uint8)
        cv2.rectangle(label, (2, 2), (width - 3, height - 3), (25, 28, 30), 2)
        font, scale, thick = cv2.FONT_HERSHEY_DUPLEX, 2.0, 3
        (text_width, text_height), _ = cv2.getTextSize(plate, font, scale, thick)
        point = ((width - text_width) // 2, (height + text_height) // 2)
        cv2.putText(label, plate, point, font, scale, (18, 20, 24), thick, cv2.LINE_AA)
        target = [[246, 255], [555, 255], [555, 340], [246, 340]]
        if name == "angled":
            target = [[233, 233], [548, 264], [558, 335], [241, 329]]
        source = [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]]
        transform = cv2.getPerspectiveTransform(np.float32(source), np.float32(target))
        cv2.warpPerspective(label, transform, (800, 480), dst=image, borderMode=cv2.BORDER_TRANSPARENT)

    if name == "low_light":
        rng = np.random.default_rng(326)
        noise = rng.normal(0, 1.2, image.shape[:2])[:, :, None]
        image = np.clip(image * 0.28 + noise, 0, 255).astype(np.uint8)
    if name == "blurred":
        image = cv2.filter2D(image, -1, np.full((1, 7), 1 / 7, dtype=np.float32))
    if name == "unreadable":
        image = cv2.GaussianBlur(image, (0, 0), 12)
    return image


def main():
    SAMPLES.mkdir(exist_ok=True)
    manifest = []
    for name, plate, expected, description in CASES:
        filename = f"{name}.jpg"
        if not cv2.imwrite(str(SAMPLES / filename), scene(name, plate), [cv2.IMWRITE_JPEG_QUALITY, 92]):
            raise OSError(f"Could not write {filename}")
        manifest.append({"file": filename, "plate_in_image": plate, "expected": expected,
                         "description": description})
    (SAMPLES / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
