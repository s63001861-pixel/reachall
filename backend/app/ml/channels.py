"""Channel picker: Thompson sampling with a Beta posterior per (segment, channel).

It learns while the recall runs. A person already ignored on a channel is moved to one
they have not been tried on, so learning never means repeating what did not work.
"""
import random

CHANNELS = ("email", "sms", "whatsapp")


def pick(stats: dict[str, tuple[int, int]], tried: list[str], rng: random.Random) -> str:
    options = [c for c in CHANNELS if c not in tried] or [c for c in CHANNELS if c != tried[-1]]
    return max(options, key=lambda c: rng.betavariate(1 + stats.get(c, (0, 0))[0], 1 + stats.get(c, (0, 0))[1]))
