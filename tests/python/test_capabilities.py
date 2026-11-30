import pytest

from vedit_core.capabilities import Capability, CapabilityRegistry
from vedit_core.schemas import validate


def test_failing_provider_becomes_error_capability():
    reg = CapabilityRegistry()
    reg.register("ok", "M05", lambda: [Capability("a", "M05", "A", "available")])

    def broken():
        raise RuntimeError("boom")

    reg.register("broken", "M06", broken)
    report = reg.report()
    validate("capability", report)
    by_id = {c["id"]: c for c in report["capabilities"]}
    assert by_id["a"]["status"] == "available"
    assert by_id["provider.broken"]["status"] == "error"
    assert "boom" in by_id["provider.broken"]["reason"]


def test_missing_requirement_cascades():
    reg = CapabilityRegistry()
    reg.register(
        "x",
        "M05",
        lambda: [
            Capability("base", "M05", "Base", "missing_dependency"),
            Capability("mid", "M05", "Mid", "available", requires=["base"]),
            Capability("top", "M05", "Top", "available", requires=["mid"]),
            Capability("ghost", "M05", "Ghost", "available", requires=["does-not-exist"]),
        ],
    )
    by_id = {c.id: c for c in reg.detect()}
    assert by_id["mid"].status == "missing_dependency"
    assert by_id["top"].status == "missing_dependency"
    assert "does-not-exist" in by_id["ghost"].reason


@pytest.mark.integration
def test_real_engine_capabilities_detect_ffmpeg():
    from vedit_engine import capabilities as engine_caps

    reg = CapabilityRegistry()
    engine_caps.register(reg)
    report = reg.report()
    validate("capability", report)
    by_id = {c["id"]: c for c in report["capabilities"]}
    assert by_id["ffmpeg"]["status"] == "available"
    assert by_id["encoder.libx264"]["status"] == "available"
    assert by_id["subtitles.burn_in"]["status"] == "available"
    # NVENC depende del equipo: debe resolverse a un estado concreto, nunca quedar sin determinar.
    assert by_id["encoder.h264_nvenc"]["status"] in {"available", "disabled", "missing_dependency"}
