"""Invoice operations. The dashboard is read-only on the database; every change goes
through these endpoints so the agent remains the single writer of application data."""

import time
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status

from invoice_auditor.api.dependencies import container, require_api_key, runner
from invoice_auditor.api.schemas import CorrectionRequest, ReviewDecision, UploadResult, WorkflowResult
from invoice_auditor.container import Container
from invoice_auditor.domain.corrections import CorrectionError, apply_corrections, current_value, validate_field_name
from invoice_auditor.domain.enums import ProcessingStatus
from invoice_auditor.graph.runner import WorkflowError, WorkflowRunner

router = APIRouter(prefix="/invoices", tags=["invoices"], dependencies=[Depends(require_api_key)])


def _invoice(c: Container, invoice_id: str) -> dict[str, Any]:
    row = c.repo.get_invoice(invoice_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invoice not found")
    return row


@router.post("/upload", response_model=UploadResult, status_code=status.HTTP_202_ACCEPTED)
async def upload(request: Request, file: UploadFile = File(...), c: Container = Depends(container)) -> UploadResult:
    files_cfg = c.config.guardrails["files"]
    name = file.filename or "upload"
    if not any(name.lower().endswith(ext) for ext in files_cfg["allowed_extensions"]):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "accepted formats: PDF, DOCX, PNG, JPEG, TIFF")
    content = await file.read(int(files_cfg["max_size_mb"]) * 1024 * 1024 + 1)
    if len(content) > int(files_cfg["max_size_mb"]) * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"limit is {files_cfg['max_size_mb']} MB")
    stored = c.files.save_upload(name, content)
    return UploadResult(file_name=name, stored_as=stored.name,
                        message="Saved to the incoming folder; the monitor will pick it up within seconds.")


@router.post("/scan")
def scan_now(request: Request) -> dict[str, int]:
    monitor = getattr(request.app.state, "monitor", None)
    if monitor is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "the invoice monitor is disabled")
    return monitor.scan_once()


@router.post("/{invoice_id}/corrections", response_model=WorkflowResult)
def correct(invoice_id: str, body: CorrectionRequest, c: Container = Depends(container),
            workflow: WorkflowRunner = Depends(runner)) -> dict[str, Any]:
    row = _invoice(c, invoice_id)
    if row["processing_status"] in (ProcessingStatus.PROCESSING.value, ProcessingStatus.DETECTED.value):
        raise HTTPException(status.HTTP_409_CONFLICT, "invoice is still being processed")
    if row["raw_extracted_text"] is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing was extracted from this file; upload a readable copy")

    effective = apply_corrections(c.repo.load_fields(invoice_id), c.repo.latest_corrections(invoice_id))
    try:
        for item in body.corrections:
            validate_field_name(item.field_name, effective)
            apply_corrections(effective, [item.model_dump()])  # validates the value without storing it
    except CorrectionError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    feedback_ids = [
        c.repo.insert_feedback(invoice_id, feedback_type="correction", field_name=item.field_name,
                               original_value=current_value(effective, item.field_name),
                               corrected_value=item.corrected_value, comment=body.comment,
                               corrected_by=body.corrected_by)
        for item in body.corrections
    ]
    try:
        return workflow.revalidate(invoice_id, feedback_ids)
    except WorkflowError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/{invoice_id}/review", response_model=WorkflowResult)
def review(invoice_id: str, body: ReviewDecision, c: Container = Depends(container),
           workflow: WorkflowRunner = Depends(runner)) -> dict[str, Any]:
    _invoice(c, invoice_id)
    try:
        return workflow.resume_review(invoice_id, body.model_dump())
    except WorkflowError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/{invoice_id}/retry", response_model=WorkflowResult)
def retry(invoice_id: str, c: Container = Depends(container),
          workflow: WorkflowRunner = Depends(runner)) -> dict[str, Any]:
    """Re-run a failed invoice from its archived file (new thread, same audit record)."""
    row = _invoice(c, invoice_id)
    if row["processing_status"] != ProcessingStatus.FAILED.value or row["file_type"] == "unsupported":
        raise HTTPException(status.HTTP_409_CONFLICT, "only failed, supported files can be retried")
    return workflow.process({
        "invoice_id": invoice_id, "thread_id": f"process:{invoice_id}:retry-{int(time.time())}",
        "file_path": row["file_path"],
        "file_name": row["file_name"], "file_type": row["file_type"], "checksum": row["file_checksum"],
    })
