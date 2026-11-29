"""Canonical typed response-agent output contract."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ResponseAgentObservation(BaseModel):
    """Minimal non-mutating response-agent observation DTO."""

    model_config = ConfigDict(extra="forbid", strict=True)

    response: str = Field(min_length=1, pattern=r"\S")


__all__ = ["ResponseAgentObservation"]
