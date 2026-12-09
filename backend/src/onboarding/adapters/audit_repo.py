"""Append-only, hash-chained audit log. Call it inside the same transaction as the change."""

import json
from typing import Any

from sqlalchemy import Connection, text

from onboarding.domain.audit.chain import GENESIS, event_hash

_LOCK_KEY = 74_201  # advisory lock that serializes chain appends


def append(
    conn: Connection,
    actor: str,
    action: str,
    entity: str,
    entity_id: str,
    payload: dict[str, Any] | None = None,
) -> None:
    payload = payload or {}
    conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    prev = conn.execute(text("SELECT hash FROM audit_event ORDER BY id DESC LIMIT 1")).scalar()
    prev_hash = prev or GENESIS
    body = {
        "actor": actor,
        "action": action,
        "entity": entity,
        "entity_id": entity_id,
        "payload": payload,
    }
    conn.execute(
        text(
            "INSERT INTO audit_event (actor, action, entity, entity_id, payload, prev_hash, hash) "
            "VALUES (:actor, :action, :entity, :entity_id, CAST(:payload AS jsonb), :prev, :hash)"
        ),
        {
            **body,
            "payload": json.dumps(payload),
            "prev": prev_hash,
            "hash": event_hash(prev_hash, body),
        },
    )


def list_events(conn: Connection, entity_id: str | None = None) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, actor, action, entity, entity_id, payload, at, prev_hash, hash FROM audit_event"
    )
    params: dict[str, Any] = {}
    if entity_id:
        sql += (
            " WHERE entity_id = :eid OR payload->>'case_id' = :eid"
            " OR coalesce(payload->'case_ids', '[]'::jsonb) ? :eid"
        )
        params["eid"] = entity_id
    rows = conn.execute(text(sql + " ORDER BY id"), params).mappings().all()
    return [dict(r) for r in rows]
