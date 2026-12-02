"""STM32F103C8T6 bxCAN timing search and CAN_BTR encoding."""

from dataclasses import dataclass
from fractions import Fraction
from heapq import nsmallest

MAX_PCLK1_HZ = 36_000_000
MAX_BITRATE_HZ = 1_000_000
MAX_PRESCALER = 1024
PPM = 1_000_000


@dataclass(frozen=True)
class TimingCandidate:
    prescaler: int
    bs1: int
    bs2: int
    sjw: int
    total_tq: int
    bitrate_hz: float
    bitrate_error_ppm: float
    sample_point_pct: float
    sample_error_pp: float
    can_btr: str


@dataclass(frozen=True)
class _Timing:
    prescaler: int
    bs1: int
    bs2: int
    sjw: int
    bitrate: Fraction
    bitrate_error: Fraction
    sample_point: Fraction
    sample_error: Fraction

    @property
    def total_tq(self) -> int:
        return 1 + self.bs1 + self.bs2

    def rank(self) -> tuple[Fraction, Fraction, int, int, int, int]:
        return (self.bitrate_error, self.sample_error, -self.total_tq, self.prescaler, self.bs1, self.bs2)

    def public(self) -> TimingCandidate:
        btr = (self.prescaler - 1) | ((self.bs1 - 1) << 16) | ((self.bs2 - 1) << 20) | ((self.sjw - 1) << 24)
        return TimingCandidate(
            prescaler=self.prescaler, bs1=self.bs1, bs2=self.bs2, sjw=self.sjw, total_tq=self.total_tq,
            bitrate_hz=round(float(self.bitrate), 6),
            bitrate_error_ppm=round(float(self.bitrate_error * PPM), 6),
            sample_point_pct=round(float(self.sample_point), 6), sample_error_pp=round(float(self.sample_error), 6),
            can_btr=f"0x{btr:08X}",
        )


def _ceil_div(numerator: int, denominator: int) -> int:
    return (numerator + denominator - 1) // denominator


def calculate_timing(
    clock_hz: int, target_bitrate: int, target_sample_pct: Fraction, sjw: int, tolerance_ppm: int, limit: int,
) -> tuple[int, list[TimingCandidate], TimingCandidate | None]:
    """Return the match count, top matches and a closest legal setting if none match."""
    matches = []
    neighbours = []
    for bs1 in range(sjw, 17):
        for bs2 in range(sjw, 9):
            total = 1 + bs1 + bs2
            rate_factor = target_bitrate * total
            sample = Fraction(100 * (1 + bs1), total)
            sample_error = abs(sample - target_sample_pct)
            hardware_min = max(1, _ceil_div(clock_hz, MAX_BITRATE_HZ * total))
            # Invert the bitrate tolerance to get the exact integer prescaler interval.
            low = max(hardware_min, _ceil_div(clock_hz * PPM, rate_factor * (PPM + tolerance_ppm)))
            high = min(MAX_PRESCALER, clock_hz * PPM // (rate_factor * (PPM - tolerance_ppm)))
            if low <= high:
                prescalers = range(low, high + 1)
                target = matches
            else:
                ideal_floor = clock_hz // rate_factor
                prescalers = {min(MAX_PRESCALER, max(hardware_min, brp)) for brp in (ideal_floor, ideal_floor + 1)}
                target = neighbours
            for brp in prescalers:
                bitrate = Fraction(clock_hz, brp * total)
                error = abs(bitrate - target_bitrate) / target_bitrate
                target.append(_Timing(brp, bs1, bs2, sjw, bitrate, error, sample, sample_error))

    best = nsmallest(limit, matches, key=_Timing.rank)
    closest = min(neighbours, key=_Timing.rank).public() if not matches and neighbours else None
    return len(matches), [option.public() for option in best], closest
