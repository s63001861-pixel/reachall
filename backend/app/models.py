import time

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

# Case life cycle: unreached -> contacted -> opened -> stopped -> review -> safe
#                                  \-> escalated (human call) ----^
STATUSES = ("unreached", "contacted", "opened", "stopped", "review", "escalated", "safe")


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    price_paise: Mapped[int] = mapped_column(Integer)
    disable_step: Mapped[str] = mapped_column(String(200))


class Batch(Base):
    __tablename__ = "batches"
    code: Mapped[str] = mapped_column(String(24), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    product: Mapped[Product] = relationship(lazy="joined")


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(20), default="")
    city: Mapped[str] = mapped_column(String(40), default="")
    segment: Mapped[str] = mapped_column(String(16), default="web")  # where they bought: web | app | store
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    batch_code: Mapped[str] = mapped_column(ForeignKey("batches.code"), index=True)
    amount_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="created")  # created | paid | refunded
    rzp_order_id: Mapped[str] = mapped_column(String(40), default="", index=True)
    rzp_payment_id: Mapped[str] = mapped_column(String(40), default="", index=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    customer: Mapped[Customer] = relationship(lazy="joined")
    batch: Mapped[Batch] = relationship(lazy="joined")


class Complaint(Base):
    __tablename__ = "complaints"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_code: Mapped[str] = mapped_column(ForeignKey("batches.code"), index=True)
    text: Mapped[str] = mapped_column(String(300))
    severity: Mapped[int] = mapped_column(Integer, default=1)  # 1 annoyance, 2 fault, 3 danger
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Recall(Base):
    __tablename__ = "recalls"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_code: Mapped[str] = mapped_column(ForeignKey("batches.code"), unique=True)
    hazard: Mapped[str] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(10))  # critical | high | moderate
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | closed
    created_at: Mapped[float] = mapped_column(Float)
    closed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    batch: Mapped[Batch] = relationship(lazy="joined")


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = (UniqueConstraint("recall_id", "order_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    recall_id: Mapped[int] = mapped_column(ForeignKey("recalls.id"), index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    status: Mapped[str] = mapped_column(String(12), default="unreached", index=True)
    code: Mapped[str] = mapped_column(String(4))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_action_at: Mapped[float] = mapped_column(Float, index=True)
    refund_status: Mapped[str] = mapped_column(String(12), default="none")  # none | queued | sent | done | failed
    updated_at: Mapped[float] = mapped_column(Float)
    order: Mapped[Order] = relationship(lazy="joined")


class Attempt(Base):
    __tablename__ = "attempts"
    __table_args__ = (UniqueConstraint("case_id", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(10))
    sent_at: Mapped[float] = mapped_column(Float)
    outcome: Mapped[str] = mapped_column(String(10), default="waiting")  # waiting | answered | ignored


class Proof(Base):
    __tablename__ = "proofs"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    file: Mapped[str] = mapped_column(String(80))
    phash: Mapped[str] = mapped_column(String(64))
    read_code: Mapped[str] = mapped_column(String(4), default="")
    confidence: Mapped[float] = mapped_column(Float, default=0)
    verdict: Mapped[str] = mapped_column(String(10))  # accepted | review | rejected
    reason: Mapped[str] = mapped_column(String(200))
    decided_by: Mapped[str] = mapped_column(String(20), default="")
    created_at: Mapped[float] = mapped_column(Float)


class ChannelStat(Base):
    """Beta posterior behind the channel picker."""
    __tablename__ = "channel_stats"
    segment: Mapped[str] = mapped_column(String(16), primary_key=True)
    channel: Mapped[str] = mapped_column(String(10), primary_key=True)
    wins: Mapped[int] = mapped_column(Integer, default=0)
    losses: Mapped[int] = mapped_column(Integer, default=0)


class Outbox(Base):
    """Side effects, saved in the same transaction as the change that caused them."""
    __tablename__ = "outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)  # same key = same effect, only once
    kind: Mapped[str] = mapped_column(String(12))  # message | refund | hubspot | n8n
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    payload: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    tries: Mapped[int] = mapped_column(Integer, default=0)
    next_try: Mapped[float] = mapped_column(Float, default=0)
    mode: Mapped[str] = mapped_column(String(6), default="")  # live | mock
    result: Mapped[str] = mapped_column(String(300), default="")


class LedgerEntry(Base):
    __tablename__ = "ledger"
    __table_args__ = (UniqueConstraint("recall_id", "seq"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    recall_id: Mapped[int] = mapped_column(ForeignKey("recalls.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str] = mapped_column(Text)
    at: Mapped[float] = mapped_column(Float)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class WebhookSeen(Base):
    __tablename__ = "webhooks_seen"
    event_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    at: Mapped[float] = mapped_column(Float, default=time.time)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(30), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))
