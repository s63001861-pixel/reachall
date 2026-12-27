"""Compare the learning channel picker with fixed orders, on the SIMULATED buyers.  python ml/evaluate_channels.py"""
import json
import os
import random
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, ROOT)
os.environ.setdefault("DATABASE_URL", "sqlite://")
from app.ml import channels  # noqa: E402
from app.sim import ANSWERS  # noqa: E402


def recall(policy, rng, buyers=200, per_round=25):
    stats = {seg: {c: [0, 0] for c in channels.CHANNELS} for seg in ANSWERS}
    people = [[rng.choices(list(ANSWERS), (4, 4, 2))[0], []] for _ in range(buyers)]
    first, messages = 0, 0
    for i in range(0, buyers, per_round):  # answers from one group are known before the next is messaged
        for p in people[i:i + per_round]:
            for n in range(3):
                seg, tried = p
                c = channels.pick({k: tuple(v) for k, v in stats[seg].items()}, tried, rng) if policy == "learning" else policy[n]
                tried.append(c)
                messages += 1
                hit = rng.random() < ANSWERS[seg][c]
                stats[seg][c][0 if hit else 1] += 1
                if hit:
                    first += n == 0
                    break
    return first / buyers, messages / buyers


out = {}
for name, pol in (("learning", "learning"), ("fixed_email_sms_whatsapp", ("email", "sms", "whatsapp")),
                  ("fixed_whatsapp_email_sms", ("whatsapp", "email", "sms"))):
    r = [recall(pol, random.Random(i)) for i in range(400)]
    out[name] = {"answered_first_message": round(sum(x[0] for x in r) / 400, 3), "messages_per_buyer": round(sum(x[1] for x in r) / 400, 2)}
print(json.dumps(out, indent=1))
