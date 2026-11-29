"""The invoice file volume. Files are never stored in PostgreSQL; the database keeps their
path and checksum. In production this would be object storage (S3) with the same contract."""

import logging
import re
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(name: str) -> str:
    return _SAFE.sub("_", Path(name).name).strip("._") or "file"


class FileStore:
    def __init__(self, incoming: Path, archive: Path, reports: Path) -> None:
        self.incoming, self.archive, self.reports = incoming, archive, reports

    def ensure_dirs(self) -> None:
        for directory in (self.incoming, self.archive, self.reports, self.archive / "duplicates"):
            directory.mkdir(parents=True, exist_ok=True)

    def archive_file(self, path: Path, checksum: str, *, duplicate: bool = False) -> Path:
        """Move a file out of the incoming folder. Falls back to leaving it in place (the
        checksum check still prevents reprocessing) if the bind mount is read-only."""
        target_dir = self.archive / "duplicates" if duplicate else self.archive / checksum[:2]
        target = target_dir / (f"{checksum[:12]}_{safe_name(path.name)}")
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), target)
            return target
        except OSError as exc:
            logger.warning("could not archive %s (%s); leaving it in place", path.name, exc)
            return path

    def save_upload(self, filename: str, content: bytes) -> Path:
        target = self.incoming / safe_name(filename)
        counter = 1
        while target.exists():
            target = self.incoming / f"{target.stem}_{counter}{target.suffix}"
            counter += 1
        partial = target.with_suffix(target.suffix + ".part")
        partial.write_bytes(content)
        partial.rename(target)  # atomic: the monitor never sees a half-written file
        return target

    def write_report(self, folder: str, run_number: int, files: dict[str, str]) -> Path:
        directory = self.reports / safe_name(folder) / f"run-{run_number:03d}"
        directory.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (directory / name).write_text(content, encoding="utf-8")
        return directory
