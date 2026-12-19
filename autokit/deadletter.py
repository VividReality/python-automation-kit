"""Dead-letter queue: failed items are kept (JSON Lines) for inspection and replay, never lost."""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path


class DeadLetterQueue:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def push(self, payload, error, stage=""):
        entry = {"id": uuid.uuid4().hex, "at": datetime.now(timezone.utc).isoformat(),
                 "stage": stage, "error": f"{type(error).__name__}: {error}", "payload": payload}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")
        return entry["id"]

    def items(self):
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def replay(self, handler):
        """Call handler(payload) for each item; keep only the ones that fail again.

        Returns (succeeded, still_failing) counts.
        """
        ok, remaining = 0, []
        snapshot = self.items()
        seen = {e["id"] for e in snapshot}
        for entry in snapshot:
            try:
                handler(entry["payload"])
                ok += 1
            except Exception as exc:  # noqa: BLE001 - we record any failure and keep the item
                entry["error"] = f"{type(exc).__name__}: {exc}"
                entry["retries"] = entry.get("retries", 0) + 1
                remaining.append(entry)
        # Keep anything another process pushed while we were replaying (narrows the race; not a full lock).
        remaining += [e for e in self.items() if e["id"] not in seen]
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(e, default=str) + "\n" for e in remaining), encoding="utf-8")
        tmp.replace(self.path)
        return ok, len(remaining)
