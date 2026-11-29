"""Checks a file before any parser touches it: extension, size and magic bytes."""

from dataclasses import dataclass
from pathlib import Path

from invoice_auditor.domain.enums import FileType

_MAGIC = {
    FileType.PDF: [b"%PDF"],
    FileType.DOCX: [b"PK\x03\x04"],
    FileType.IMAGE: [b"\x89PNG", b"\xff\xd8\xff", b"II*\x00", b"MM\x00*"],
}
_EXTENSIONS = {
    ".pdf": FileType.PDF,
    ".docx": FileType.DOCX,
    ".png": FileType.IMAGE,
    ".jpg": FileType.IMAGE,
    ".jpeg": FileType.IMAGE,
    ".tif": FileType.IMAGE,
    ".tiff": FileType.IMAGE,
}


@dataclass
class FileVerdict:
    file_type: FileType
    accepted: bool
    reason: str | None = None


def classify_file(path: Path, *, allowed_extensions: list[str], max_size_mb: float) -> FileVerdict:
    ext = path.suffix.lower()
    file_type = _EXTENSIONS.get(ext, FileType.UNSUPPORTED)
    if ext not in allowed_extensions or file_type is FileType.UNSUPPORTED:
        return FileVerdict(FileType.UNSUPPORTED, False, f"unsupported file type '{ext or 'none'}'")
    size = path.stat().st_size
    if size == 0:
        return FileVerdict(file_type, False, "file is empty")
    if size > max_size_mb * 1024 * 1024:
        return FileVerdict(file_type, False, f"file is larger than {max_size_mb} MB")
    with path.open("rb") as fh:
        head = fh.read(8)
    if not any(head.startswith(sig) for sig in _MAGIC[file_type]):
        return FileVerdict(file_type, False, f"content does not look like a {file_type.value} file")
    return FileVerdict(file_type, True)
