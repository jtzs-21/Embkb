from decimal import Decimal

from pydantic import BaseModel, Field

from embkb.core.can_timing import MAX_BITRATE_HZ, MAX_PCLK1_HZ, TimingCandidate
from embkb.schemas.rag import Citation


class CanTimingRequest(BaseModel):
    pclk1_hz: int = Field(strict=True, gt=0, le=MAX_PCLK1_HZ)
    bitrate_hz: int = Field(strict=True, gt=0, le=MAX_BITRATE_HZ)
    sample_point_pct: Decimal = Field(default=Decimal("87.5"), gt=0, lt=100, decimal_places=2)
    sjw: int = Field(default=1, strict=True, ge=1, le=4)
    max_bitrate_error_ppm: int = Field(default=0, strict=True, ge=0, le=100_000)
    limit: int = Field(default=5, strict=True, ge=1, le=20)


class CanTimingResponse(BaseModel):
    match_count: int
    candidates: list[TimingCandidate]
    closest: TimingCandidate | None
    citations: list[Citation]
