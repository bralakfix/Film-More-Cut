from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from vedit_core import timebase as tb


def test_shared_frame_rate_cases(timebase_cases):
    assert tb.FLICKS_PER_SECOND == timebase_cases["flicks_per_second"]
    for case in timebase_cases["frame_rates"]:
        rate = tb.parse_rate(case["rate"])
        assert tb.is_exact_rate(rate), case
        assert tb.frames_to_flicks(1, rate) == case["frame_flicks"]
        assert tb.frames_to_flicks(1000, rate) == case["frame_1000"]


def test_shared_sample_rate_cases(timebase_cases):
    for case in timebase_cases["sample_rates"]:
        assert tb.is_exact_rate(case["rate"])
        assert tb.samples_to_flicks(1, case["rate"]) == case["sample_flicks"]


def test_shared_timecodes(timebase_cases):
    for case in timebase_cases["timecodes"]:
        assert tb.format_timecode(case["flicks"], tb.parse_rate(case["rate"])) == case["tc"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("30000/1001", Fraction(30000, 1001)),
        ("29.97", Fraction(30000, 1001)),
        ("25", Fraction(25)),
        (60, Fraction(60)),
        (23.976, Fraction(24000, 1001)),
    ],
)
def test_parse_rate(text, expected):
    assert tb.parse_rate(text) == expected


@pytest.mark.parametrize("bad", ["0", "-25", "0/1"])
def test_parse_rate_rejects_non_positive(bad):
    with pytest.raises(ValueError):
        tb.parse_rate(bad)


RATES = [tb.parse_rate(r) for r in ("24", "25", "30", "50", "60", "24000/1001", "30000/1001", "60000/1001")]


@given(frame=st.integers(min_value=0, max_value=10_000_000), rate=st.sampled_from(RATES))
def test_frame_roundtrip_is_exact(frame, rate):
    assert tb.flicks_to_frames(tb.frames_to_flicks(frame, rate), rate) == frame


@given(sample=st.integers(min_value=0, max_value=48000 * 3600 * 10), rate=st.sampled_from([44100, 48000, 96000]))
def test_sample_roundtrip_is_exact(sample, rate):
    assert tb.flicks_to_samples(tb.samples_to_flicks(sample, rate), rate) == sample


@given(flicks=st.integers(min_value=0, max_value=tb.FLICKS_PER_SECOND * 3600 * 10), rate=st.sampled_from(RATES))
def test_snap_lands_on_frame_boundary(flicks, rate):
    snapped = tb.snap_to_frame(flicks, rate)
    assert tb.frames_to_flicks(tb.flicks_to_frames(snapped, rate), rate) == snapped
    assert abs(snapped - flicks) <= tb.frame_duration(rate) / 2 + 1


def test_ten_hours_fit_in_js_safe_integer():
    assert tb.seconds_to_flicks(10 * 3600) < 2**53
