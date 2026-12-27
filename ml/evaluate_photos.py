"""Score the CNN on single digits and on whole drawn photos.   python ml/evaluate_photos.py --data /path/to/mnist"""
import argparse
import gzip
import json
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "app", "ml")
ap = argparse.ArgumentParser()
ap.add_argument("--data", required=True)
args = ap.parse_args()
read = lambda n, skip: np.frombuffer(gzip.open(os.path.join(args.data, n + "-ubyte.gz")).read(), np.uint8, offset=skip)
Xte, yte = read("t10k-images-idx3", 16).reshape(-1, 28, 28), read("t10k-labels-idx1", 8).astype(np.int32)

from app.ml import code_reader, fake_photo  # noqa: E402

pred, _ = code_reader.classify(Xte.astype(np.float32) / 255)
fake_photo._BANK = {"x": Xte[5000:], "y": yte[5000:]}  # not the digits used by the demo
result = {"digit_test_accuracy": round(float((pred == yte).mean()), 4), "digit_test_images": len(yte)}
AUTO = 0.90
for name, hard in (("clean", False), ("blurry", True)):
    r, right, auto, wrong_auto, n = np.random.default_rng(5), 0, 0, 0, 500
    for _ in range(n):
        code = "".join(str(d) for d in r.integers(0, 10, 4))
        got = code_reader.read_code(fake_photo.make_photo(code, r, hard))
        right += got.code == code
        if got.confidence >= AUTO:
            auto += 1
            wrong_auto += got.code != code
    result[f"photos_{name}"] = {"photos": n, "whole_code_correct": right / n, "read_confidently": auto / n,
                                "confident_but_wrong": wrong_auto / max(auto, 1)}
result["note"] = "Photos are computer-drawn scenes with real handwritten test digits, not real phone photos."
json.dump(result, open(os.path.join(OUT, "digits_metrics.json"), "w"), indent=1)
print(json.dumps(result, indent=1))
