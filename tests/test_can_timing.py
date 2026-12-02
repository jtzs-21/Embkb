"""Deterministic search and register encoding for the STM32F103C8T6 tool."""

from fractions import Fraction

import pytest
from fastapi.testclient import TestClient

from embkb.api import app
from embkb.core.can_timing import calculate_timing

INPUT = {"pclk1_hz": 36_000_000, "bitrate_hz": 500_000, "sample_point_pct": 87.5}


def test_can_timing_api_returns_encoded_setting_and_manual_pages():
    response = TestClient(app).post("/api/rag/can/timing", json=INPUT)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["closest"] is None
    assert result["match_count"] > len(result["candidates"]) == 5
    option = result["candidates"][0]
    assert option == {
        "prescaler": 9, "bs1": 6, "bs2": 1, "sjw": 1, "total_tq": 8,
        "bitrate_hz": 500_000, "bitrate_error_ppm": 0, "sample_point_pct": 87.5,
        "sample_error_pp": 0, "can_btr": "0x00050008",
    }
    assert [citation["page_start"] for citation in result["citations"]] == [77, 542, 558, 571]
    assert all(citation["source_url"].endswith(f"#page={citation['page_start']}") for citation in result["citations"])


@pytest.mark.parametrize(("field", "value"), [
    ("pclk1_hz", 36_000_001), ("bitrate_hz", 1_000_001), ("sjw", 5),
    ("sample_point_pct", 99.999), ("max_bitrate_error_ppm", -1),
])
def test_can_timing_rejects_invalid_inputs(field, value):
    response = TestClient(app).post("/api/rag/can/timing", json={**INPUT, field: value})
    assert response.status_code == 422


def test_error_comparison_uses_exact_precision():
    count, matches, closest = calculate_timing(36_000_000, 333_333, Fraction("87.5"), 1, 1, 5)
    assert count == 0 and matches == []
    assert closest is not None
    assert closest.bitrate_error_ppm == 1.000001
    count, matches, closest = calculate_timing(36_000_000, 333_333, Fraction("87.5"), 1, 2, 5)
    assert count and matches[0].bitrate_error_ppm == 1.000001
    assert closest is None


@pytest.mark.parametrize(("clock", "target", "sjw", "tolerance"), [
    (36_000_000, 1_000_000, 4, 100_000),
    (8_000_000, 1500, 2, 5000),
    (8_000_000, 125_000, 1, 100),
])
def test_prescaler_interval_agrees_with_exhaustive_search(clock, target, sjw, tolerance):
    count, matches, _ = calculate_timing(clock, target, Fraction("87.5"), sjw, tolerance, 10)
    expected = 0
    for bs1 in range(sjw, 17):
        for bs2 in range(sjw, 9):
            for brp in range(1, 1025):
                divisor = brp * (1 + bs1 + bs2)
                base = divisor * target
                expected += clock <= divisor * 1_000_000 and abs(clock - base) * 1_000_000 <= tolerance * base
    assert count == expected
    for option in matches:
        register = int(option.can_btr, 16)
        assert register & 0xC000FC00 == 0
        assert (register & 0x3FF) + 1 == option.prescaler
        assert ((register >> 16) & 0xF) + 1 == option.bs1
        assert ((register >> 20) & 0x7) + 1 == option.bs2
        assert ((register >> 24) & 0x3) + 1 == option.sjw == sjw
        assert min(option.bs1, option.bs2) >= sjw
