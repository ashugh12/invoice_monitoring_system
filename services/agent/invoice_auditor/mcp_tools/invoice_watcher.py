"""Invoice-Watcher Tool: lists settled files in the incoming folder with their checksum,
routed file type and whether that content has already been audited."""

import hashlib
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.guardrails.file_guard import classify_file

_checksum_cache: dict[tuple[str, int, float], str] = {}


def sha256_file(path: Path) -> str:
    stat = path.stat()
    key = (str(path), stat.st_size, stat.st_mtime)
    if key not in _checksum_cache:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                digest.update(block)
        _checksum_cache[key] = digest.hexdigest()
    return _checksum_cache[key]


def scan_incoming() -> dict[str, Any]:
    c = get_container()
    file_cfg = c.config.guardrails["files"]
    now = time.time()
    files, pending = [], 0
    for path in sorted(c.settings.incoming_dir.iterdir()) if c.settings.incoming_dir.exists() else []:
        if not path.is_file() or path.name.startswith(".") or path.suffix == ".part":
            continue
        if now - path.stat().st_mtime < c.settings.file_settle_seconds:
            pending += 1  # still being written; picked up on the next scan
            continue
        verdict = classify_file(path, allowed_extensions=file_cfg["allowed_extensions"],
                                max_size_mb=float(file_cfg["max_size_mb"]))
        files.append({
            "path": str(path), "name": path.name, "size": path.stat().st_size, "checksum": sha256_file(path),
            "file_type": verdict.file_type.value, "accepted": verdict.accepted, "reason": verdict.reason,
        })
    known = c.repo.known_checksums([f["checksum"] for f in files])
    for f in files:
        f["already_audited"] = f["checksum"] in known
    return {"files": files, "pending": pending, "scanned_at": datetime.now(UTC).isoformat()}
