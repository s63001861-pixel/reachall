"""Early warning: is a batch getting more complaints than its sales explain?

Each batch is compared with the complaint rate of all OTHER batches of the same product,
using an exact conditional test for two Poisson rates. The threshold is divided by the number of batches
checked, so scanning many batches does not create false alarms.
"""
import math
import re

DANGER = re.compile(r"smok|fire|burn|spark|shock|explo|melt|swell|swollen|bleed|vomit|chok|injur|hospital", re.I)
FAULT = re.compile(r"hot|heat|stopp|broke|crack|leak|smell|rash|loose|dead|fault", re.I)
ALPHA = 0.01


def severity(text: str) -> int:
    return 3 if DANGER.search(text) else 2 if FAULT.search(text) else 1


def binomial_tail(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p)"""
    return min(1.0, sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))) if k > 0 else 1.0


def scan(rows: list[dict]) -> list[dict]:
    """rows: batch, product, sold, complaints, danger"""
    out = []
    for r in rows:
        peers = [q for q in rows if q["product"] == r["product"] and q["batch"] != r["batch"]]
        sold, seen = sum(q["sold"] for q in peers), sum(q["complaints"] for q in peers)
        # If the batch were normal, each complaint would land on it in proportion to its sales.
        total, share = seen + r["complaints"], r["sold"] / max(1, sold + r["sold"])
        expected = seen * r["sold"] / sold if sold else 0.0
        p = binomial_tail(r["complaints"], total, share) if sold else 1.0
        level = "ok"
        if r["sold"] and r["complaints"] >= 3 and p < ALPHA / len(rows):
            level = "alarm" if r["danger"] else "watch"
        elif r["danger"]:
            level = "watch"
        out.append({**r, "expected": round(expected, 1), "p": p, "level": level})
    return sorted(out, key=lambda r: ({"alarm": 0, "watch": 1, "ok": 2}[r["level"]], r["p"]))
