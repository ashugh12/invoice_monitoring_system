"""Invoice-Monitor Agent: watches the incoming folder and starts one audit per new invoice.

Design for a live mailbox (not implemented here, per the brief): an IMAP/Graph API poller
would save attachments into the same incoming folder (or object storage), so everything
downstream of the folder is unchanged. See docs/architecture.md.

Every detected file is recorded: new files get an invoice_audit row (claimed atomically by
checksum), duplicates and rejected files get a file_events row.
"""

import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.domain.enums import FileType, ProcessingStatus
from invoice_auditor.mcp_tools.client import tools_for
from invoice_auditor.observability import metrics

logger = logging.getLogger(__name__)
AGENT = "invoice_monitor_agent"


def new_thread_id(kind: str, invoice_id: str, run: int = 1) -> str:
    return f"{kind}:{invoice_id}:{run}"


class InvoiceMonitorAgent:
    def __init__(self, runner: Any) -> None:
        self.runner = runner
        self.c = get_container()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pool = ThreadPoolExecutor(max_workers=self.c.settings.max_concurrent_invoices,
                                        thread_name_prefix="invoice-worker")
        self._scan_lock = threading.Lock()

    # ---- lifecycle -----------------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="invoice-monitor", daemon=True)
        self._thread.start()
        logger.info("invoice monitor watching %s every %.0fs", self.c.settings.incoming_dir,
                    self.c.settings.monitor_poll_seconds)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.scan_once()
            except Exception:
                logger.exception("monitor scan failed")
            self._stop.wait(self.c.settings.monitor_poll_seconds)

    def _process_safely(self, invoice: dict[str, Any]) -> None:
        """Worker entry point: an exception must never disappear inside a thread pool."""
        try:
            self.runner.process(invoice)
        except Exception as exc:
            logger.exception("workflow for %s crashed", invoice["file_name"])
            try:
                self.c.repo.mark_failed(invoice["invoice_id"], f"workflow crashed: {exc}")
            except Exception:
                logger.exception("could not record failure for %s", invoice["invoice_id"])

    # ---- one scan --------------------------------------------------------------------
    def scan_once(self) -> dict[str, int]:
        with self._scan_lock:
            listing = tools_for(AGENT).call("invoice_watcher")
            counts = {"new": 0, "duplicate": 0, "rejected": 0, "pending": listing.get("pending", 0)}
            for item in listing["files"]:
                outcome = self._handle(item)
                counts[outcome] += 1
            return counts

    def _handle(self, item: dict[str, Any]) -> str:
        path = Path(item["path"])
        if item["already_audited"]:
            original = self.c.repo.find_by_checksum(item["checksum"])
            archived = self.c.files.archive_file(path, item["checksum"], duplicate=True)
            self.c.repo.record_file_event(
                file_name=item["name"], file_path=str(archived), checksum=item["checksum"],
                event_type="duplicate_skipped", invoice_id=str(original["invoice_id"]) if original else None,
                detail=f"same content as {original['file_name']}" if original else "checksum already audited")
            metrics.FILES_DETECTED.labels(outcome="duplicate").inc()
            logger.info("duplicate skipped: %s", item["name"])
            return "duplicate"

        invoice_id = str(uuid.uuid4())
        thread_id = new_thread_id("process", invoice_id)
        accepted = item["accepted"]
        claimed = self.c.repo.claim_file(
            invoice_id=invoice_id, file_name=item["name"], file_path=item["path"], checksum=item["checksum"],
            file_type=item["file_type"], size=item["size"], thread_id=thread_id,
            status=ProcessingStatus.PROCESSING if accepted else ProcessingStatus.FAILED,
            error=None if accepted else item["reason"],
        )
        if not claimed:  # another worker/replica won the race for this checksum
            return "duplicate"
        archived = self.c.files.archive_file(path, item["checksum"])
        self.c.repo.update_file_path(invoice_id, str(archived))
        self.c.repo.record_file_event(file_name=item["name"], file_path=str(archived), checksum=item["checksum"],
                                      event_type="detected" if accepted else "unsupported",
                                      detail=item["reason"], invoice_id=invoice_id)
        if not accepted:
            metrics.FILES_DETECTED.labels(outcome="rejected").inc()
            logger.warning("file rejected: %s (%s)", item["name"], item["reason"])
            return "rejected"

        metrics.FILES_DETECTED.labels(outcome="new").inc()
        logger.info("new invoice %s -> %s", item["name"], invoice_id)
        self._pool.submit(self._process_safely, {
            "invoice_id": invoice_id, "thread_id": thread_id, "file_path": str(archived),
            "file_name": item["name"], "file_type": FileType(item["file_type"]).value, "checksum": item["checksum"],
        })
        return "new"
