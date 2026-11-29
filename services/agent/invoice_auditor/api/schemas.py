"""Request and response bodies of the agent API."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class CorrectionItem(BaseModel):
    field_name: str = Field(examples=["po_number", "line_items[1].unit_price"])
    corrected_value: str | None


class CorrectionRequest(BaseModel):
    corrections: list[CorrectionItem] = Field(min_length=1, max_length=50)
    corrected_by: str = Field(min_length=1, max_length=128)
    comment: str | None = Field(default=None, max_length=2000)


class ReviewDecision(BaseModel):
    decision: Literal["approve", "reject"]
    reviewer: str = Field(min_length=1, max_length=128)
    comment: str | None = Field(default=None, max_length=2000)


class WorkflowResult(BaseModel):
    invoice_id: str
    thread_id: str
    status: str
    recommendation: str | None = None
    run_number: int | None = None
    agent_steps: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    invoice_ids: list[str] | None = None
    vendor: str | None = None
    session_id: str = "dashboard"


class UploadResult(BaseModel):
    file_name: str
    stored_as: str
    message: str
