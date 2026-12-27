"""Simulated buyers for the demo. They use the same functions a real buyer's phone would call,
including uploading a photo that the CNN has to read. Some try to cheat."""
import logging
import random
import threading
import time

import cv2
import numpy as np
from sqlalchemy import select

from . import clock, config, service, worker
from .ml.fake_photo import make_photo
from .models import Attempt, Case, Customer, Order, Proof, Recall

log = logging.getLogger("reachall.sim")
# Hidden from the channel picker: how likely each kind of buyer is to answer one message.
ANSWERS = {"web": {"email": .50, "sms": .18, "whatsapp": .30}, "app": {"email": .12, "sms": .22, "whatsapp": .62},
           "store": {"email": .10, "sms": .48, "whatsapp": .26}}
running = threading.Event()
_np = np.random.default_rng()


def persona(customer_id: int) -> str:
    r = random.Random(customer_id * 7919).random()
    return "silent" if r < .03 else "reuses_photo" if r < .06 else "wrong_code" if r < .09 else "honest"


def _jpeg(rgb) -> bytes:
    return cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()


def _photo(s, case: Case, who: str) -> bytes:
    first_try = not s.scalar(select(Proof.id).where(Proof.case_id == case.id).limit(1))
    if who == "reuses_photo" and first_try:
        other = s.scalar(select(Proof.file).where(Proof.case_id != case.id).limit(1))
        if other:
            img = cv2.imread(f"{config.UPLOAD_DIR}/{other}")
            if img is not None:
                return cv2.imencode(".jpg", cv2.convertScaleAbs(img, alpha=1.06, beta=4))[1].tobytes()
    if who == "wrong_code" and first_try:
        return _jpeg(make_photo(f"{(int(case.code) + 1111) % 10000:04d}", _np))
    return _jpeg(make_photo(case.code, _np, hard=_np.random() < .15))


def step(hours: float = 1.0) -> None:
    with service.tx() as s:
        clock.advance(s, hours * 3600)
    if config.CHASE_ENGINE == "builtin":
        worker.chase(simulated_only=True)
    with service.tx() as s:
        cases = s.scalars(select(Case).join(Recall, Recall.id == Case.recall_id).join(Order, Order.id == Case.order_id)
                          .join(Customer, Customer.id == Order.customer_id)
                          .where(Recall.status == "active", Customer.simulated.is_(True),
                                 Case.status.in_(("contacted", "opened", "stopped", "escalated")))).all()
        for c in cases:
            who, r = persona(c.order.customer_id), random.random()
            if c.status == "contacted":
                a = s.scalar(select(Attempt).where(Attempt.case_id == c.id).order_by(Attempt.number.desc()).limit(1))
                p = 0 if who == "silent" else ANSWERS[c.order.customer.segment][a.channel]
                if r < 1 - (1 - p) ** (hours / 4):  # p is the chance of answering within 4 hours
                    service.opened(s, c)
            elif c.status == "opened" and r < .45:
                service.stopped(s, c)
            elif c.status == "stopped" and r < .30:
                service.submit_proof(s, c, _photo(s, c, who))
            elif c.status == "escalated" and who != "silent" and r < .08:  # a person got them on the phone
                service.stopped(s, c)


def _loop() -> None:
    while True:
        running.wait()
        started = time.time()
        try:
            with worker.busy:
                if running.is_set():
                    step()
                    worker.deliver()
        except Exception:
            log.exception("simulation step failed")
            running.clear()
        time.sleep(max(0.05, 0.9 - (time.time() - started)))


def start_thread() -> None:
    threading.Thread(target=_loop, daemon=True, name="simulation").start()
