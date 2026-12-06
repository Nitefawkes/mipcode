"""Rebuild captured frames. Record historical Redis evidence separately from a fresh restart."""
import argparse
import hashlib
import json
from pathlib import Path
import sys


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sealed_reader(folder):
    index = folder / "evidence-file-hashes.json"
    files = {row["path"].replace("\\", "/"): row for row in json.loads(index.read_bytes())["files"]}
    def read(path):
        data = path.read_bytes()
        row = files[path.relative_to(folder).as_posix()]
        if len(data) != row["bytes"] or sha(data) != row["sha256"]:
            raise ValueError(f"Archive integrity failure: {path.name}")
        return data
    return read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("engine", "packet_archive", "persistence_archive", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.engine.resolve()))
    from services.context_memory_wire import native_codex_request
    root = args.packet_archive
    read = sealed_reader(root)
    frames = []
    for path in sorted((root / "live-shadow").rglob("native-turn-start.jsonl")):
        actual = read(path)
        msg = json.loads(actual)
        arguments = json.loads(read(path.with_name("actual-engine-provider-arguments.json")))
        receipt = json.loads(read(path.with_name("native-result.json")))
        exact = native_codex_request("generate_with_usage", (), arguments,
                                     thread_id=msg["params"]["threadId"], request_id=msg["id"])
        reserved = native_codex_request("generate_with_usage", (), arguments)
        if actual != exact or not len(actual) <= len(reserved) <= 8192:
            raise ValueError("Full-frame serializer or transport bound differs")
        if len(receipt["frames"]) != 1 or receipt["frames"][0]["sha256"] != sha(actual):
            raise ValueError("Capture does not match its native receipt")
        frames.append({"case":path.relative_to(root / "live-shadow").parts[0], "fixture":path.parent.name,
                       "actual_bytes":len(actual), "reserved_bytes":len(reserved), "frame_sha256":sha(actual)})
    if len(frames) != 24:
        raise ValueError("Incomplete frame corpus")
    restart_bytes = read(root / "fixture-restart-result.json")
    restart = json.loads(restart_bytes)
    assert restart["passed"] and restart["old_run_id"] != restart["new_run_id"]
    assert restart["same_container_image_volume"] and restart["fixed_deadlines_preserved"]
    assert restart["writer_absent"] and restart["evicted_keys"] == 0
    assert (restart["retained_reservations_survived"], restart["source_and_pin_records_survived"]) == (3, 66)
    archive = args.persistence_archive
    persistence_bytes = sealed_reader(archive)(archive / "persistence-results.json")
    persistence = json.loads(persistence_bytes)
    for phase in ("crash", "restored", "original_restarted"):
        observation = persistence[phase]
        assert observation["receipts_equal"] and observation["events"] == 5420
        aof = observation["metrics"]["persistence"]
        assert aof["aof_last_write_status"] == "ok" and aof["aof_current_size"] > 0
    assert len(persistence["backup_file_sha256"]) >= 1
    result = {
        "scope": "current serializer against archived native bytes; historical Redis receipts",
        "frame_cap_bytes": 8192, "frames": frames,
        "serializer_sha256":sha((args.engine / "services/context_memory_wire.py").read_bytes()),
        "archive_manifest_sha256":sha((root / "evidence-file-hashes.json").read_bytes()),
        "restart_receipt_sha256":sha(restart_bytes), "persistence_receipt_sha256":sha(persistence_bytes),
        "archived_restart":{k:restart[k] for k in ("completed_at", "retained_reservations_survived",
                            "source_and_pin_records_survived", "fixed_deadlines_preserved", "evicted_keys")},
        "fresh_redis_restart_verified": False,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
