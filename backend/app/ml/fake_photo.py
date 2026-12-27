"""Draws the photos that SIMULATED buyers upload, using real handwritten digits that
the CNN never saw in training (MNIST test split). Used by the demo and the evaluation."""
import os

import cv2
import numpy as np

_BANK = None


def _bank():
    global _BANK
    if _BANK is None:
        _BANK = np.load(os.path.join(os.path.dirname(__file__), "demo_digits.npz"))
    return _BANK


def make_photo(code: str, rng: np.random.Generator, hard: bool = False) -> np.ndarray:
    H, W = 480, 640
    base = np.array([rng.integers(70, 150), rng.integers(60, 120), rng.integers(50, 110)], np.float32)
    img = np.ones((H, W, 3), np.float32) * base
    grain = cv2.resize(rng.normal(0, 14, (H // 6, 4)).astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)
    img += grain[..., None]
    # the recalled item with its cable cut
    ix, iy = int(rng.integers(40, 90)), int(rng.integers(50, 210))
    body = tuple(int(v) for v in rng.integers(20, 75, 3))
    cv2.rectangle(img, (ix, iy), (ix + 150, iy + 105), body, -1, cv2.LINE_AA)
    cv2.rectangle(img, (ix + 12, iy + 12), (ix + 138, iy + 93), tuple(c + 25 for c in body), 2, cv2.LINE_AA)
    cv2.line(img, (ix + 75, iy + 105), (ix + 60, iy + 190), body, 9, cv2.LINE_AA)
    cv2.line(img, (ix + 100, iy + 215), (ix + 170, iy + 225), body, 9, cv2.LINE_AA)
    # paper with the handwritten code
    paper = np.full((150, 370), float(rng.integers(215, 245)), np.float32)
    ink = float(rng.integers(20, 70))
    x = int(rng.integers(12, 30))
    for ch in code:
        choices = np.flatnonzero(_bank()["y"] == int(ch))
        d = _bank()["x"][rng.choice(choices)].astype(np.float32) / 255
        size = int(rng.integers(78, 98))
        d = np.clip(cv2.resize(d, (size, size), interpolation=cv2.INTER_CUBIC), 0, 1)
        y = int(rng.integers(20, 40))
        w = min(size, 370 - x)
        region = paper[y:y + size, x:x + w]
        region[:] = region * (1 - d[:, :w]) + ink * d[:, :w]
        x += int(rng.integers(80, 87))
    M = cv2.getRotationMatrix2D((185, 75), float(rng.uniform(-7, 7)), 1)
    M[:, 2] += [int(rng.integers(225, 255)), int(rng.integers(120, 270))]
    warped = cv2.warpAffine(paper, M, (W, H))
    mask = cv2.warpAffine(np.ones_like(paper), M, (W, H))[..., None]
    img = img * (1 - mask) + warped[..., None] * mask
    # light falloff, blur, sensor noise
    gx = np.linspace(rng.uniform(0.75, 1), rng.uniform(0.75, 1), W, dtype=np.float32)
    img *= gx[None, :, None]
    img = cv2.GaussianBlur(img, (0, 0), float(rng.uniform(0.5, 2.6 if hard else 1.1)))
    img += rng.normal(0, 12 if hard else 4, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)
