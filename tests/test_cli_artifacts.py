"""CLI opt-in export happens after a run, never during parsing or dry-run."""

from __future__ import annotations

from partest_atlas import artifacts as atlas
from partest_load import cli
from partest_load.configs.endpoints import load_endpoints
from partest_load.configs.profiles import load_profile
from partest_load.core.metrics import RunMetrics
from test_cli import ENDPOINTS_YAML, PROFILE_YAML


def test_cli_appends_a_valid_load_profile_after_the_saved_run(tmp_path, monkeypatch):
    endpoints_path = tmp_path / "endpoints.yaml"
    endpoints_path.write_text(ENDPOINTS_YAML, encoding="utf-8")
    profile_path = tmp_path / "steady.yaml"
    profile_path.write_text(PROFILE_YAML, encoding="utf-8")
    artifact_path = tmp_path / "atlas" / "load.json"

    async def no_network_run(endpoint, profile):
        return [], RunMetrics(
            total_requests=1,
            success_requests=1,
            success_rate=1.0,
            real_rps=1.0,
            duration_sec=1.0,
            p50_ms=10.0,
            p95_ms=10.0,
            p99_ms=10.0,
            max_ms=10.0,
        ), []

    monkeypatch.setattr(cli, "run_load_test", no_network_run)
    args = cli.build_parser().parse_args(
        [
            "--endpoints", str(endpoints_path),
            "--endpoint", "items",
            "--profile", str(profile_path),
            "--results-root", str(tmp_path / "results"),
            "--atlas-artifact", str(artifact_path),
        ]
    )

    code = cli._run(load_endpoints(endpoints_path)["items"], load_profile(profile_path), args)

    assert code == cli.EXIT_OK
    doc = atlas.read(artifact_path)
    assert atlas.validate(doc) == []
    assert len(doc["profiles"]) == 1
    assert doc["profiles"][0]["operation"]["key"] == "POST /v1/items"
    assert doc["profiles"][0]["metrics"]["degradationStatus"] == "not_measured"
