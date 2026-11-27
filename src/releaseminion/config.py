"""Runtime and collector guardrail configuration for ReleaseMinion."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CollectorScopeConfig(BaseModel):
    """Enforce structured API/CLI/doc delta collection rather than raw git diffs."""

    collect_raw_git_diffs: bool = Field(
        default=False,
        description="Must remain False; Stage 1 extracts structured deltas only.",
    )
    include_public_exports: bool = True
    include_cli_surface: bool = True
    include_doc_symbol_refs: bool = True
    max_findings: int = Field(default=10, ge=1, le=50)
    max_model_requests: int = Field(default=8, ge=1, le=30)


class ReleaseMinionConfig(BaseModel):
    """Top-level configuration for a ReleaseMinion run."""

    collector: CollectorScopeConfig = Field(default_factory=CollectorScopeConfig)
    agent_id: str | None = None
    config_path: str | None = None
    session_id: str = "releaseminion-default"
