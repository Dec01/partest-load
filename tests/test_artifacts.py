"""Portable load.profile export: identity, metrics, retention and safe writes."""

from __future__ import annotations

import json

import pytest

from partest_atlas import artifacts as atlas
from partest_load.artifacts import (
    LoadArtifactError,
    append_load_profile,
    operation_identity,
    profile_record,
    record_from_run,
    write_load_profile,
)


def _metrics(total=100, success=95):
    return {
        "total_requests": total,
        "success_count": success,
        "success_rate": success / total if total else 0.0,
        "error_rate_pct": (total - success) / total * 100.0 if total else 0.0,
        "real_rps": 20.0 if total else 0.0,
        "duration_sec": 5.0,
        "p50_ms": 10.0 if total else 0.0,
        "p95_ms": 50.0 if total else 0.0,
        "p99_ms": 90.0 if total else 0.0,
        "max_latency_ms": 120.0 if total else 0.0,
        "errors_by_type": {"server_5xx": 2, "timeout": 3} if total > success else {},
        "saturation_point_concurrency": 40,
        "degradation_slope_pct_per_min": 0.0,
        "degradation_status": "stable",
        "degradation_measured": True,
    }


def _record(run_id="run-1", **kwargs):
    values = {
        "operation": "GET /items/{itemId}",
        "profile_name": "steady-read",
        "profile_type": "linear",
        "run_id": run_id,
        "started_at": "2026-12-21T10:00:00+00:00",
        "finished_at": "2026-12-21T10:05:00+00:00",
        "metrics": _metrics(),
        "events": [],
    }
    values.update(kwargs)
    return profile_record(**values)


def test_operation_identity_uses_the_shared_canonical_shape():
    assert operation_identity("GET /items/{itemId}") == {
        "method": "GET",
        "path": "/items/{itemId}",
        "canonicalPath": "/items/{}",
        "key": "GET /items/{}",
    }


def test_metrics_include_rates_5xx_saturation_and_explicit_measured_zero():
    row = _record(events=[{"event": "stopped", "reasons": ["threshold"]}])
    metrics = row["metrics"]
    assert row["run"]["status"] == "stopped"
    assert metrics["actualRps"] == 20.0
    assert metrics["errorRequests"] == 5
    assert metrics["server5xxRequests"] == 2
    assert metrics["server5xxRatePct"] == 2.0
    assert metrics["latencyMs"] == {"p50": 10.0, "p95": 50.0, "p99": 90.0, "max": 120.0}
    assert metrics["degradationSlopePctPerMin"] == 0.0
    assert metrics["degradationStatus"] == "stable"


def test_an_empty_run_does_not_invent_latency_or_degradation():
    row = _record(metrics=_metrics(total=0, success=0), status="cancelled", finished_at=None)
    assert row["metrics"]["latencyMs"] == {"p50": None, "p95": None, "p99": None, "max": None}
    assert row["metrics"]["degradationSlopePctPerMin"] is None
    assert row["metrics"]["degradationStatus"] == "not_measured"


def test_unmeasured_degradation_is_not_stable_by_default():
    metrics = _metrics()
    metrics["degradation_measured"] = False
    row = _record(metrics=metrics)
    assert row["metrics"]["degradationSlopePctPerMin"] is None
    assert row["metrics"]["degradationStatus"] == "not_measured"


def test_roundtrip_and_exact_repeat_deduplication(tmp_path):
    path = tmp_path / "load.json"
    write_load_profile(path, [_record()])
    append_load_profile(path, [_record(), _record(run_id="run-2")])

    doc = atlas.read(path)
    assert atlas.validate(doc) == []
    assert len(doc["profiles"]) == 2
    assert {row["run"]["id"] for row in doc["profiles"]} == {"run-1", "run-2"}


def test_invalid_record_does_not_create_an_artifact(tmp_path):
    path = tmp_path / "load.json"
    row = _record()
    row["metrics"]["errorRequests"] = 99
    with pytest.raises(LoadArtifactError):
        write_load_profile(path, [row])
    assert not path.exists()


def test_interrupted_rewrite_preserves_the_previous_artifact(tmp_path, monkeypatch):
    path = tmp_path / "load.json"
    write_load_profile(path, [_record()])

    def boom(*args, **kwargs):
        raise RuntimeError("interrupted")

    monkeypatch.setattr(json, "dump", boom)
    with pytest.raises(RuntimeError):
        append_load_profile(path, [_record(run_id="run-2")])
    assert [row["run"]["id"] for row in atlas.read(path)["profiles"]] == ["run-1"]


def test_stored_run_conversion_never_exports_raw_results():
    stored = {
        "run_id": "run-1",
        "operation": "GET /items/{id}",
        "profile_name": "steady-read",
        "started_at": "2026-12-21T10:00:00+00:00",
        "finished_at": "2026-12-21T10:05:00+00:00",
        "config_snapshot": {"profile": {"type": "linear"}},
        "metrics": _metrics(),
        "events": [],
        "raw_results": [{"payload": {"token": "must-not-export"}}],
    }
    row = record_from_run(stored)
    assert row["profile"]["type"] == "linear"
    assert "rawResults" not in row and "raw_results" not in row
    assert "must-not-export" not in json.dumps(row)
