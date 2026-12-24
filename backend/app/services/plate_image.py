"""Find and straighten likely single-line plate regions."""
import cv2
import numpy as np


def _ordered_corners(polygon):
    # A horizontally mounted camera sees two left and two right corners.
    points = polygon.reshape(4, 2)
    left, right = np.split(points[np.argsort(points[:, 0])], 2)
    top_left, bottom_left = left[np.argsort(left[:, 1])]
    top_right, bottom_right = right[np.argsort(right[:, 1])]
    return np.float32([top_left, top_right, bottom_right, bottom_left])


def _rectified_crop(gray, polygon):
    tl, tr, br, bl = corners = _ordered_corners(polygon)
    width = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    height = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    if width < 65 or height < 18 or not 1.8 <= width / height <= 7:
        return None
    target = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
    straightened = cv2.warpPerspective(gray, cv2.getPerspectiveTransform(corners, target), (width, height))
    trim_x, trim_y = max(1, width // 30), max(1, height // 18)
    return straightened[trim_y:-trim_y, trim_x:-trim_x]


def _iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    width = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    height = max(0, min(ay + ah, by + bh) - max(ay, by))
    shared = width * height
    return shared / (aw * ah + bw * bh - shared)


def _screen_crop(gray):
    """Recover a bright phone display when the edge mask merges thin strokes."""
    if gray.shape[1] > 640:
        return None
    mask = cv2.threshold(gray, 190, 255, cv2.THRESH_BINARY)[1]
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:3]:
        if not gray.size * 0.08 <= cv2.contourArea(contour) <= gray.size * 0.85:
            continue
        poly = cv2.approxPolyDP(contour, 0.035 * cv2.arcLength(contour, True), True)
        if len(poly) != 4 or not cv2.isContourConvex(poly):
            continue
        crop = _rectified_crop(gray, poly)
        if crop is None:
            continue
        low, median = np.percentile(crop, (5, 50))
        if median >= 220 and median - low >= 35:
            return crop
    return None


def _ocr_input(crop):
    crop = cv2.normalize(crop, None, 0, 255, cv2.NORM_MINMAX)
    height, width = crop.shape
    crop = cv2.resize(crop, (round(width * 64 / height), 64), interpolation=cv2.INTER_CUBIC)
    return cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)


def plate_crops(jpeg: bytes):
    image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    filtered = cv2.bilateralFilter(gray, 5, 35, 35)
    contrast = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(filtered)
    edges = cv2.Canny(contrast, 35, 110)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    min_area, max_area = gray.size * 0.0015, gray.size * 0.85
    crops, boxes = [], []
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:60]:
        if not min_area <= cv2.contourArea(contour) <= max_area:
            continue
        polygon = cv2.approxPolyDP(contour, 0.025 * cv2.arcLength(contour, True), True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        box = cv2.boundingRect(polygon)
        if any(_iou(box, previous) > 0.70 for previous in boxes):
            continue
        crop = _rectified_crop(contrast, polygon)
        if crop is None:
            continue
        lo, hi = np.percentile(crop, (10, 90))
        if hi - lo < 24:
            continue
        crops.append(_ocr_input(crop))
        boxes.append(box)
        if len(crops) == 4:
            break
    screen = _screen_crop(gray)
    if screen is not None and len(crops) < 4:
        crops.append(_ocr_input(screen))
    return crops
