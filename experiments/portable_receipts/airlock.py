"""Target 20. One local, single-threaded session and one synthetic append."""

from dataclasses import dataclass
import hashlib
import json
import sqlite3


def canonical(value) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def sha256(value) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Request:
    caller: str
    intent_id: str
    frame: dict
    action: str
    destination: str
    payload: str

    def __post_init__(self):
        fields = (self.caller, self.intent_id, self.action, self.destination, self.payload)
        if not all(isinstance(field, str) and field.strip() for field in fields):
            raise ValueError("missing caller, intent or action field")

    def binding(self) -> dict:
        return {
            "hydration_sha256": sha256(self.frame),
            "action_sha256": sha256(
                {
                    "action": self.action,
                    "destination": self.destination,
                    "payload": self.payload,
                }
            ),
        }


@dataclass(frozen=True)
class Result:
    status: str
    receipt: dict | None = None


class Airlock:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.revision = 0
        self._current = None
        db.executescript("""
            CREATE TABLE effects (
                effect_id INTEGER PRIMARY KEY, caller TEXT, intent_id TEXT,
                action TEXT, destination TEXT, payload TEXT
            );
            CREATE TABLE receipts (
                caller TEXT, token TEXT, body TEXT NOT NULL, PRIMARY KEY (caller, token)
            );
        """)

    def publish(self, sources: dict[str, str], *, omissions: list[str], pins: dict) -> dict:
        """Trusted publisher chooses the projection. Keep an independent copy."""
        if not set(omissions) <= sources.keys() or len(set(omissions)) != len(omissions):
            raise ValueError("invalid omissions")
        self.revision += 1
        snapshot = {"revision": self.revision, "sources": sources, "pins": pins}
        visible = {k: v for k, v in sources.items() if k not in omissions}
        frame = {
            "revision": self.revision,
            "snapshot_sha256": sha256(snapshot),
            "context": {"sources": visible, "pins": pins},
            "omissions": sorted(omissions),
        }
        self._current = canonical(frame)
        return json.loads(self._current)

    def _key(self, request: Request) -> tuple[str, str]:
        return request.caller, request.intent_id

    def probe(self, request: Request) -> Result:
        """Read historical evidence only. An absent record never triggers a write."""
        row = self.db.execute(
            "SELECT body FROM receipts WHERE caller = ? AND token = ?", self._key(request)
        ).fetchone()
        if row is None:
            return Result("unknown")
        receipt = json.loads(row[0])
        if any(receipt[k] != v for k, v in request.binding().items()):
            return Result("intent_collision")
        return Result("replayed", receipt)

    def _refusal(self, frame: dict) -> str | None:
        current = json.loads(self._current) if self._current is not None else None
        if current is None or frame.get("snapshot_sha256") != current["snapshot_sha256"]:
            return "stale_snapshot"
        if canonical(frame) != self._current:
            return "invalid_hydration"
        states = {pin["state"] for pin in current["context"]["pins"].values()}
        if "conflict" in states:
            return "conflicting_pins"
        if states != {"active"}:
            return "inactive_pin"
        return None

    def submit(self, request: Request) -> Result:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            previous = self.probe(request)
            if previous.status != "unknown":
                return previous
            refusal = self._refusal(request.frame)
            if refusal:
                return Result(refusal)

            effect = self.db.execute(
                """INSERT INTO effects (caller, intent_id, action, destination, payload)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    request.caller,
                    request.intent_id,
                    request.action,
                    request.destination,
                    request.payload,
                ),
            )
            receipt = {
                "caller": request.caller,
                "intent_id": request.intent_id,
                "snapshot_sha256": request.frame["snapshot_sha256"],
                **request.binding(),
                "effect_id": effect.lastrowid,
            }
            self.db.execute(
                "INSERT INTO receipts VALUES (?, ?, ?)", (*self._key(request), canonical(receipt))
            )
            return Result("committed", receipt)
