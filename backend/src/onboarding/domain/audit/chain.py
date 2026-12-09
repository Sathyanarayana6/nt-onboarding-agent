"""Hash chain for the append-only audit log. Tampering with any event breaks every later hash."""

import hashlib
import json
from typing import Any

GENESIS = "0" * 64


def event_hash(prev_hash: str, event: dict[str, Any]) -> str:
    canonical = json.dumps(event, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256((prev_hash + canonical).encode()).hexdigest()


def verify_chain(events: list[dict[str, Any]]) -> int | None:
    """Return the id of the first event whose hash does not match, or None if intact.

    Each event dict has keys: id, prev_hash, hash, and the hashed fields
    actor, action, entity, entity_id, payload.
    """
    prev = GENESIS
    for e in events:
        body = {k: e[k] for k in ("actor", "action", "entity", "entity_id", "payload")}
        if e["prev_hash"] != prev or event_hash(prev, body) != e["hash"]:
            return int(e["id"])
        prev = e["hash"]
    return None
