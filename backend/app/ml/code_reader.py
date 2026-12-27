"""Reads the handwritten 4-digit code in a buyer's photo.

1. OpenCV finds dark, digit-sized marks that sit in a row on light paper.
2. A small CNN (trained on MNIST, exported to ONNX) reads each mark.

The reader never sees the expected code, so it cannot be biased towards a match.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import cv2
import numpy as np
import onnxruntime as ort

_MODEL = os.path.join(os.path.dirname(__file__), "digits.onnx")
_session: ort.InferenceSession | None = None


def _net() -> ort.InferenceSession:
    global _session
    if _session is None:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        _session = ort.InferenceSession(_MODEL, opts, providers=["CPUExecutionProvider"])
    return _session


@dataclass
class CodeRead:
    code: str | None
    confidence: float  # weakest digit, 0..1


def to_mnist(mark: np.ndarray) -> np.ndarray:
    """White-on-black mark -> 28x28, scaled to 20 px and centred by mass, like MNIST."""
    h, w = mark.shape
    s = 20.0 / max(h, w)
    small = cv2.resize(mark, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    out = np.zeros((28, 28), np.float32)
    y, x = (28 - small.shape[0]) // 2, (28 - small.shape[1]) // 2
    out[y:y + small.shape[0], x:x + small.shape[1]] = small
    m = cv2.moments(out)
    if m["m00"] > 0:
        shift = np.float32([[1, 0, 13.5 - m["m10"] / m["m00"]], [0, 1, 13.5 - m["m01"] / m["m00"]]])
        out = cv2.warpAffine(out, shift, (28, 28))
    peak = out.max()
    return out / peak if peak > 0 else out


def classify(batch: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    logits = _net().run(None, {"image": batch.reshape(-1, 1, 28, 28).astype(np.float32)})[0]
    p = np.exp(logits - logits.max(1, keepdims=True))
    p /= p.sum(1, keepdims=True)
    return p.argmax(1), p.max(1)


def _rows_of_four(boxes):
    """Groups of 4 neighbours with similar height, on one line, evenly close together."""
    boxes = sorted(boxes)
    for i, first in enumerate(boxes):
        row = [first]
        for b in boxes[i + 1:]:
            x, y, w, h = row[-1]
            bx, by, bw, bh = b
            tall = max(h, bh)
            if bx - (x + w) > 1.6 * tall:
                break
            if (min(h, bh) > 0.4 * tall and abs((by + bh / 2) - (y + h / 2)) < 0.75 * tall
                    and bx + bw / 2 > x + w * 0.7):
                row.append(b)
                if len(row) == 4:
                    yield row
                    break


def read_code(rgb: np.ndarray) -> CodeRead:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    scale = 900 / max(gray.shape)
    if scale < 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    H, W = gray.shape
    best = CodeRead(None, 0.0)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    for block in (31, 61):
        ink = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, block, 14)
        n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        boxes, ids = [], {}
        for k in range(1, n):
            x, y, w, h, area = (int(v) for v in stats[k])
            if not (0.03 * H < h < 0.5 * H and w < 1.6 * h and area > 0.05 * w * h and area > 25):
                continue
            pad = max(3, h // 8)
            ring = gray[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
            if np.percentile(ring, 75) < 110:  # must be on light paper
                continue
            boxes.append((x, y, w, h))
            ids[(x, y, w, h)] = k
        if len(boxes) > 150:
            continue
        for row in _rows_of_four(boxes):
            crops = []
            for (x, y, w, h) in row:
                # keep this mark plus loose bits of the same digit, but not its neighbours
                others = [ids[b] for b in row if b != (x, y, w, h)]
                patch = labels[y:y + h, x:x + w]
                mask = ((patch > 0) & ~np.isin(patch, others)).astype(np.uint8)
                mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))
                region = gray[y:y + h, x:x + w].astype(np.float32)
                paper = np.percentile(gray[max(0, y - 4):y + h + 4, max(0, x - 4):x + w + 4], 85)
                crops.append(to_mnist(np.clip(paper - region, 0, 255) * mask))
            digits, conf = classify(np.stack(crops))
            if conf.min() > best.confidence:
                best = CodeRead("".join(map(str, digits)), float(conf.min()))
    return best


def photo_hash(rgb: np.ndarray) -> str:
    """256-bit perceptual hash from the low frequencies of the picture (DCT).
    Survives re-saving, resizing and brightness edits; two separate photos differ widely."""
    g = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (64, 64), interpolation=cv2.INTER_AREA)
    low = cv2.dct(g.astype(np.float32))[:17, :17].flatten()[1:257]
    bits = low > np.median(low)
    return f"{int(''.join('1' if b else '0' for b in bits), 2):064x}"


def hash_distance(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()
