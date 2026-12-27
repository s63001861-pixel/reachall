"""Demo clock. The chase loop thinks in hours and days; the demo skips ahead instead of waiting."""
import time

from .models import Setting


def now(s) -> float:
    row = s.get(Setting, "clock_offset")
    return time.time() + (float(row.value) if row else 0.0)


def advance(s, seconds: float) -> None:
    row = s.get(Setting, "clock_offset")
    if row:
        row.value = str(float(row.value) + seconds)
    else:
        s.add(Setting(key="clock_offset", value=str(seconds)))
    s.flush()
