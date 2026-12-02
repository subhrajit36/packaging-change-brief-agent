"""Pydantic models shared by the parser, agent, validator, API and exports.

Everything the UI shows is one of these models, so the frontend types in
`frontend/src/types.ts` mirror this file.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

BBox = tuple[float, float, float, float]  # x0, y0, x1, y1 in PDF points, top-left origin

Origin = Literal["email", "rule", "agent", "user"]
Confidence = Literal["high", "med", "low"]
# VERIFIED       current value found verbatim in the parsed artwork text of the cited element
# VERIFIED_SHEET element has no text layer (e.g. barcode) and the value matches the content sheet
# UNVERIFIED     the AI's claim could not be matched: show a warning, never trust silently
# NOT_APPLICABLE nothing to verify (new element / placeholder / graphic)
Verification = Literal["VERIFIED", "VERIFIED_SHEET", "UNVERIFIED", "NOT_APPLICABLE"]
RowStatus = Literal["pending", "needs_review", "accepted", "rejected"]


class Element(BaseModel):
    id: str  # stable semantic id, e.g. "back.net_weight"
    panel: str  # e.g. "back", "front", "front_top_flap"
    label: str  # human-readable name for the brief
    kind: Literal["text", "graphic", "barcode", "image"]
    text: str | None = None  # whitespace-normalised text (None for graphics)
    lines: list[str] = Field(default_factory=list)
    bbox: BBox
    font: str | None = None
    size: float | None = None
    hidden: bool = False  # occluded by later artwork (leftover layer)
    notes: list[str] = Field(default_factory=list)
    line_widths: list[float] = Field(default_factory=list)  # pt, for the copy-fit check


class Panel(BaseModel):
    id: str
    label: str
    bbox: BBox


class ParsedArtwork(BaseModel):
    width: float
    height: float
    image_scale: float  # PNG pixels per PDF point
    panels: list[Panel]
    elements: list[Element]
    dropped: list[str] = Field(default_factory=list)  # guide text removed, for the debug view


class SpecField(BaseModel):
    name: str
    value: str
    note: str | None = None
    section: str


class Spec(BaseModel):
    fields: dict[str, SpecField]
    nutrition: dict[str, dict[str, str]]  # nutrient -> {"amount": "15g", "dv": "2.2%*"}
    nutrition_basis: str | None = None  # the column header the sheet uses, e.g. "250g"


class BriefRow(BaseModel):
    id: str
    element_id: str
    element: str  # display name
    current_value: str
    new_value: str
    location: str  # human readable: "Back panel, bottom centre"
    bbox: BBox | None = None
    reason: str
    source: str  # email sentence, rule id, or "User answer Q3"
    origin: Origin
    confidence: Confidence
    verification: Verification = "NOT_APPLICABLE"
    verification_note: str | None = None
    status: RowStatus = "pending"
    warnings: list[str] = Field(default_factory=list)
    edited: bool = False


class Conflict(BaseModel):
    id: str
    description: str
    evidence: list[str]  # element ids / spec fields
    options: list[str]
    origin: Origin = "agent"
    resolution: str | None = None
    severity: Literal["blocking", "warning", "info"] = "warning"
    rule_id: str | None = None  # set when a deterministic rule raised it or recognised it
    recommendation: str | None = None


class Question(BaseModel):
    id: str
    question: str
    why_needed: str
    blocking: bool
    suggested_answers: list[str] = Field(default_factory=list)
    origin: Origin = "agent"
    answer: str | None = None
    related_elements: list[str] = Field(default_factory=list)
    rule_id: str | None = None
    # deterministic fill-in: when answered, replace `placeholder` in these row ids' new_value
    fills: list[dict] = Field(default_factory=list)


class DoNotChange(BaseModel):
    element_id: str
    element: str
    reason: str
    bbox: BBox | None = None
    origin: Origin = "agent"


class LLMCallLog(BaseModel):
    n: int
    model: str
    latency_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    stop_reason: str | None = None
    tool_calls: list[str] = Field(default_factory=list)
    retries: int = 0


class AgentEvent(BaseModel):
    """One line in the live activity stream (sent over SSE)."""

    seq: int
    kind: Literal["status", "thinking", "tool", "row", "conflict", "question", "dnc", "rule", "warning", "error", "done"]
    message: str
    data: dict | None = None


class ToolCallLog(BaseModel):
    n: int
    name: str
    input: dict
    output_summary: str
    ok: bool
    ms: int


class SessionState(BaseModel):
    """Everything about one brief. Stored as one JSON blob in SQLite."""

    id: str
    created_at: str
    email: str
    artwork_path: str
    spec_path: str
    run_count: int = 0
    running: bool = False
    provider: str = "bedrock"
    rows: list[BriefRow] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    do_not_change: list[DoNotChange] = Field(default_factory=list)
    events: list[AgentEvent] = Field(default_factory=list)
    llm_calls: list[LLMCallLog] = Field(default_factory=list)
    tool_calls: list[ToolCallLog] = Field(default_factory=list)
    agent_summary: str | None = None
    error: str | None = None
    finalised: bool = False
