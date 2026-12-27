"""Hash-chained history of a recall. Editing, deleting or reordering an entry breaks the chain.

Limit: someone able to rewrite the whole table could rebuild every hash, so the latest
hash is also sent out with each n8n event and printed on the report, as an outside witness.
"""
import hashlib
import json

from sqlalchemy import select

from .models import Case, LedgerEntry

GENESIS = "0" * 64


def _digest(prev, recall_id, seq, case_id, kind, detail, at) -> str:
    body = json.dumps([prev, recall_id, seq, case_id, kind, detail, round(at, 3)], separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def append(s, recall_id: int, kind: str, at: float, case_id: int | None = None, **detail) -> LedgerEntry:
    last = s.scalar(select(LedgerEntry).where(LedgerEntry.recall_id == recall_id)
                    .order_by(LedgerEntry.seq.desc()).limit(1))
    prev, seq, at = (last.hash, last.seq + 1, round(at, 3)) if last else (GENESIS, 1, round(at, 3))
    text = json.dumps(detail, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    e = LedgerEntry(recall_id=recall_id, seq=seq, case_id=case_id, kind=kind, detail=text, at=at, prev_hash=prev,
                    hash=_digest(prev, recall_id, seq, case_id, kind, text, at))
    s.add(e)
    s.flush()
    return e


def verify(s, recall_id: int) -> dict:
    prev, count, safe = GENESIS, 0, set()
    for e in s.scalars(select(LedgerEntry).where(LedgerEntry.recall_id == recall_id).order_by(LedgerEntry.seq)):
        count += 1
        if e.seq != count:
            return {"ok": False, "entries": count, "head": prev, "problem": f"Entry {count} is missing"}
        if e.prev_hash != prev or e.hash != _digest(prev, recall_id, e.seq, e.case_id, e.kind, e.detail, e.at):
            return {"ok": False, "entries": count, "head": prev, "problem": f"Entry {e.seq} was changed after it was written"}
        prev = e.hash
        if e.kind == "safe":
            safe.add(e.case_id)
    claimed = set(s.scalars(select(Case.id).where(Case.recall_id == recall_id, Case.status == "safe")))
    if claimed != safe:
        odd = sorted(claimed ^ safe)[0]
        return {"ok": False, "entries": count, "head": prev, "problem": f"Case {odd} is marked safe but its history disagrees"}
    return {"ok": True, "entries": count, "head": prev, "problem": ""}
