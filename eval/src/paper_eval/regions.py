"""Find one repeated, textured area inside a placed image. Executed in the PDF child."""

from collections import defaultdict
from math import ceil, sqrt

import cv2
import numpy as np
from PIL.Image import Image

from .extraction import RegionMatch, RegionScan
from .models import Box

MAX_PIXELS = 1_200_000
RADIUS = 15
MIN_PATCHES = 5
Point = tuple[int, int]
Pair = tuple[Point, Point]
Transform = tuple[int, int, int]


def _correlate(gray: np.ndarray, pair: Pair, turns: int) -> float:
    """Reject low-information backgrounds, grid lines and most type before correlation."""
    windows = []
    for x, y in pair:
        patch = gray[y - RADIUS : y + RADIUS + 1, x - RADIUS : x + RADIUS + 1]
        histogram = np.bincount((patch >> 5).ravel(), minlength=8)
        if histogram.max() > 0.5 * patch.size or (histogram > patch.size * 0.03).sum() < 5:
            return 0.0
        centered = patch.astype(np.float64) - patch.mean()
        windows.append(centered / np.linalg.norm(centered))
    return min(1.0, float(np.sum(np.rot90(windows[0], -turns) * windows[1])))


def _pdf_box(points: list[Point], size: Point, reduction: int, matrix) -> Box:
    # PDF places the source on a unit square with a bottom-left origin.
    width, height = size
    xs, ys = zip(*points, strict=True)
    corners = [
        matrix.on_point(x * reduction / width, 1 - y * reduction / height)
        for x in (min(xs) - RADIUS, max(xs) + RADIUS + 1)
        for y in (min(ys) - RADIUS, max(ys) + RADIUS + 1)
    ]
    px, py = zip(*corners, strict=True)
    return min(px), min(py), max(px), max(py)


def _candidate_pairs(gray: np.ndarray) -> tuple[int, list[Pair]]:
    # One octave. Require mutual, unambiguous neighbours among distinct features.
    detector = cv2.ORB.create(nfeatures=1500, nlevels=1)
    keypoints, desc = detector.detectAndCompute(gray, None)
    count = min(len(keypoints), 1500)
    if desc is None or count < 2 * MIN_PATCHES:
        return count, []
    neighbors = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(desc[:count], desc[:count], k=3)
    best = {}
    for i, group in enumerate(neighbors):
        choices = [m for m in group if m.trainIdx != i]
        if len(choices) != 2 or choices[0].distance > 36:
            continue
        if choices[0].distance < 0.75 * choices[1].distance:
            best[i] = choices[0].trainIdx
    pairs = []
    for i, j in best.items():
        if j <= i or best.get(j) != i:
            continue
        a, b = [(round(keypoints[k].pt[0]), round(keypoints[k].pt[1])) for k in (i, j)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        if max(abs(dx), abs(dy)) < 64:
            continue
        direction = dx if abs(dx) >= abs(dy) else dy
        pairs.append((a, b) if direction > 0 else (b, a))
    return count, pairs


def _agreeing_patches(gray: np.ndarray, group: list[Pair], turns: int):
    if turns == 2:
        # A half-turn and its inverse share the same transform. Orient the
        # entire group once along the dominant axis separating the two regions.
        delta = np.array([np.subtract(a, b) for a, b in group])
        axis = int(np.median(np.abs(delta), axis=0).argmax())
        group = [(a, b) if a[axis] < b[axis] else (b, a) for a, b in group]
    accepted: list[Pair] = []
    correlations = []
    for pair in group:
        x, y = pair[0]
        # Count spatially distinct, non-overlapping neighborhoods only.
        if any(max(abs(x - a), abs(y - b)) <= 2 * RADIUS for (a, b), _ in accepted):
            continue
        correlation = _correlate(gray, pair, turns)
        if correlation >= 0.97:
            accepted.append(pair)
            correlations.append(correlation)
    if len(accepted) < MIN_PATCHES:
        return None
    # Reject narrow rows, highly local matches and overlapping source and target boxes.
    first, second = [np.array(points) for points in zip(*accepted, strict=True)]
    if (np.ptp(first, axis=0) < 48).any():
        return None
    gap = np.maximum(first.min(0) - second.max(0), second.min(0) - first.max(0))
    if gap.max() <= 2 * RADIUS:
        return None
    return accepted, min(correlations)


def scan(pixels: Image, matrix) -> RegionScan:
    """Translation and right-angle rotations in the reduced grayscale pixel grid."""
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    reduction = ceil(sqrt(pixels.width * pixels.height / MAX_PIXELS))
    gray = np.asarray(pixels.convert("L").reduce(reduction))
    count, pairs = _candidate_pairs(gray)
    result = RegionScan(reduction=reduction, keypoints=count, candidate_pairs=len(pairs))
    groups: dict[Transform, list[Pair]] = defaultdict(list)
    for pair in pairs:
        (x, y), (u, v) = pair
        for turns in range(4):
            groups[(turns, u - x, v - y)].append(pair)
            x, y = -y, x
    for (turns, dx, dy), group in sorted(groups.items(), key=lambda item: -len(item[1])):
        if len(group) < MIN_PATCHES:
            break
        verified = _agreeing_patches(gray, group, turns)
        if verified is None:
            continue
        accepted, correlation = verified
        first, second = zip(*accepted, strict=True)
        result.match = RegionMatch(
            boxes=(
                _pdf_box(list(first), pixels.size, reduction, matrix),
                _pdf_box(list(second), pixels.size, reduction, matrix),
            ),
            clockwise_turns=turns,
            translation=(dx, dy),
            patches=len(accepted),
            min_correlation=correlation,
        )
        break
    return result
