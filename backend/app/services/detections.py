"""Audit trail of reported TA detections."""

from __future__ import annotations

import logging

from sqlalchemy import case
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.persistence.models import DetectionRow
from app.ta.model import ENGINE_VERSION, Detection

log = logging.getLogger("traderview.detections")
#: Only detections computed from real market data are written to the audit trail.
AUDITED_FEEDS = {"realtime", "delayed", "historical"}


async def record_detections(sm: async_sessionmaker[AsyncSession], instrument_id: int,
                            dets: list[Detection], *, source: str, feed_class: str) -> int:
    """Upsert into the audit table. The first sighting is kept; status moves are timestamped."""
    if not dets or feed_class not in AUDITED_FEEDS:
        return 0
    rows = []
    seen: set[str] = set()
    for d in dets:
        if d.id in seen:  # one upsert cannot touch a row twice; keep the first, flag the detector
            log.warning("duplicate detection id %s in one batch (kept the first)", d.id)
            continue
        seen.add(d.id)
        j = d.model_dump(mode="json")
        rows.append({
            "id": d.id, "instrument_id": instrument_id, "timeframe": d.timeframe,
            "kind": d.kind.value, "direction": d.direction.value, "formed_at": d.formed_at,
            "detected_at": d.detected_at, "status": d.status.value, "levels": j["levels"],
            "invalidation": d.invalidation, "invalidation_level": d.invalidation_level,
            "explanation": d.explanation, "params": j["params"], "history": j["history"],
            "engine_version": ENGINE_VERSION, "source": source, "feed_class": feed_class})
    async with sm() as db:
        for i in range(0, len(rows), 500):
            stmt = insert(DetectionRow).values(rows[i:i + 500])
            ex = stmt.excluded
            stmt = stmt.on_conflict_do_update(index_elements=["id"], set_={
                "status": ex.status, "levels": ex.levels, "history": ex.history,
                "invalidation_level": ex.invalidation_level, "explanation": ex.explanation,
                "engine_version": ex.engine_version, "source": ex.source,
                "feed_class": ex.feed_class, "last_seen_at": ex.last_seen_at,
                "status_changed_at": case(
                    (DetectionRow.status != ex.status, ex.status_changed_at),
                    else_=DetectionRow.status_changed_at),
            })
            await db.execute(stmt)
        await db.commit()
    return len(rows)
