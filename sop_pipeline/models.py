"""Typed data contracts shared by every stage. Pydantic validates all LLM output against these."""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


# --------------------------------------------------------------------------- sources & corpus
class SourceRecord(BaseModel):
    id: str
    title: str
    issuer: str
    doc_type: str
    authority_tier: int
    jurisdiction: str
    date: str
    url: str
    local_file: str | None = None
    sha256: str | None = None
    status: Literal["current", "superseded", "draft"] = "current"
    verification: Literal["verified_live", "metadata_only", "synthetic", "test_fixture"]
    ingest: bool = True
    key_provisions: list[dict[str, Any]] = []
    notes: str = ""
    superseded_by: str | None = None


class Chunk(BaseModel):
    chunk_id: str
    source_id: str
    page: int | None = None
    locator: str  # human-readable, e.g. "p.46, s.115"
    text: str
    source_sha256: str | None = None


class RetrievedChunk(Chunk):
    score: float
    rank: int


class ExcludedChunk(BaseModel):
    chunk_id: str
    source_id: str
    reason: str  # superseded | out_of_jurisdiction | injection_suspected | not_ingestable | low_score


class RetrievalResult(BaseModel):
    chapter_id: str
    queries: list[str]
    accepted: list[RetrievedChunk]
    excluded: list[ExcludedChunk] = []
    conflicts: list[str] = []
    abstain: bool = False
    abstain_reason: str = ""


# --------------------------------------------------------------------------- chapter plan
class ChapterSpec(BaseModel):
    id: str
    title: str
    kind: Literal["static", "dynamic"]
    critical: bool = False
    sequence: int
    depends_on: list[str] = []
    objective: str
    key_contents: list[str] = []
    authoritative_for: str | None = None
    required_fields: dict[str, str] = {}
    retrieval: dict[str, Any] = {}
    min_claims: int = 1
    static_file: str | None = None
    required_evidence: list[str] = []


class ChapterPlan(BaseModel):
    plan_version: str
    sop_title: str
    canonical_escalation_order: list[str]
    chapters: list[ChapterSpec]

    def get(self, cid: str) -> ChapterSpec:
        for c in self.chapters:
            if c.id == cid:
                return c
        raise KeyError(cid)


# --------------------------------------------------------------------------- writer output (LLM JSON contract)
class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chunk_id: str
    source_id: str
    locator: str
    quote: str = Field(min_length=8)


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_id: str
    text: str
    claim_type: Literal["legal", "regulatory", "operational", "clinical", "institutional"]
    evidence: list[Evidence] = []


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")
    heading: str
    body: str
    claim_ids: list[str] = []


class ProcedureStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: int
    action: str
    owner_role: str
    time_limit: str
    action_code: str | None = None  # one of canonical_escalation_order, when the step is an escalation step
    claim_ids: list[str] = []


class ChapterDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chapter_id: str
    title: str
    purpose: str
    sections: list[Section] = Field(min_length=1)
    procedure_steps: list[ProcedureStep] = []
    operational_fields: dict[str, str] = {}
    claims: list[Claim] = Field(min_length=1)
    escalation_order: list[str] = []


# --------------------------------------------------------------------------- validation, audit, state
class Severity(str, Enum):
    HARD = "hard"     # blocks acceptance / publication
    SOFT = "soft"     # costs points only


class Issue(BaseModel):
    code: str
    severity: Severity
    message: str
    path: str = ""   # JSON path in the draft, e.g. operational_fields.on_call_rota_owner


class ChapterStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"          # dynamic chapter passed validation
    STATIC = "STATIC"              # static chapter assembled
    REJECTED = "REJECTED"          # failed validation after repair budget
    NOT_GENERATED = "NOT_GENERATED"  # provider failure exhausted retries
    ABSTAINED = "ABSTAINED"        # retrieval gave no adequate evidence: refused to write
    BLOCKED = "BLOCKED"            # a dependency is unavailable


class AuditStatus(str, Enum):
    NOT_RUN = "NOT_RUN"
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"


class ChapterState(BaseModel):
    chapter_id: str
    kind: str
    status: ChapterStatus = ChapterStatus.PENDING
    audit: AuditStatus = AuditStatus.NOT_RUN
    attempts: int = 0
    repairs: int = 0
    input_hash: str | None = None
    artifact_hash: str | None = None
    artifact_path: str | None = None
    issues: list[Issue] = []
    note: str = ""
    score: float | None = None
    gates_failed: list[str] = []


class RunState(BaseModel):
    run_id: str
    created: str
    updated: str
    provider: str
    model: str
    plan_version: str
    prompt_version: str
    rubric_version: str
    faults: list[str] = []
    phase: Literal["generating", "generated", "audited", "interrupted"] = "generating"
    chapters: dict[str, ChapterState] = {}
    publication: dict[str, Any] = {}
