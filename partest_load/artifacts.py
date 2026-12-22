"""Export compact load measurements through the shared ``load.profile`` contract.

Nothing here sends traffic. Export is an explicit call after a run; raw requests, response
bodies and concrete URLs stay out of the shared artifact. The existing result store and its
``_latest`` pointers remain the detailed local history; this module adds the portable summary.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from partest.path_match import is_placeholder, split_segments

from .operation import check_operation

KIND = "load.profile"
PAYLOAD_KEY = "profiles"
COLLECTOR = "partest-load"


class LoadArtifactError(ValueError):
    """The shared artifact contract is unavailable or the record does not satisfy it."""


def _atlas():
    try:
        from partest_atlas import artifacts
    except ImportError as exc:  # pragma: no cover - depends on the installation
        raise LoadArtifactError("partest-atlas с поддержкой load.profile не установлен") from exc
    if artifacts.PAYLOAD_KEYS.get(KIND) != PAYLOAD_KEY:
        raise LoadArtifactError(
            "установленный partest-atlas не знает load.profile.profiles; обновите его перед экспортом"
        )
    return artifacts


def canonical_path(path: str) -> str:
    """Normalize only path-parameter names, using the family path matcher primitives."""
    segments = split_segments(path)
    return "/" + "/".join("{}" if is_placeholder(segment) else segment for segment in segments)


def operation_identity(operation: str) -> dict[str, str]:
    """The canonical operation object shared with ``coverage.json``."""
    checked = check_operation(operation)
    method, path = checked.split(" ", 1)
    canonical = canonical_path(path)
    return {
        "method": method,
        "path": path,
        "canonicalPath": canonical,
        "key": f"{method} {canonical}",
    }


def _get(value: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(value, Mapping) and name in value:
            return value[name]
        if hasattr(value, name):
            return getattr(value, name)
    return default


def _run_status(events: Sequence[Mapping[str, Any]], explicit: Optional[str]) -> str:
    if explicit is not None:
        return explicit
    kinds = {event.get("event") for event in events}
    if "stopped" in kinds:
        return "stopped"
    if "breached" in kinds:
        return "breached"
    return "completed"


def profile_record(
    *,
    operation: str,
    profile_name: str,
    profile_type: str,
    run_id: str,
    started_at: str,
    finished_at: Optional[str],
    metrics: Any,
    events: Sequence[Mapping[str, Any]] = (),
    status: Optional[str] = None,
) -> dict[str, Any]:
    """Build one contract record from ``RunMetrics``/``AggregatedMetrics`` or a mapping.

    ``degradation_measured`` is explicit in new runs. On older stored runs it is absent: only
    a non-null slope is accepted as evidence, so the old default zero is not promoted to a
    measurement. Fewer than 60 results likewise remains ``not_measured``.
    """
    total = int(_get(metrics, "total_requests", default=0) or 0)
    success = int(_get(metrics, "success_count", "success_requests", default=0) or 0)
    errors = total - success
    error_types = _get(metrics, "errors_by_type", default={}) or {}
    server_5xx = int(error_types.get("server_5xx", 0) or 0)
    success_rate = _get(metrics, "success_rate", default=(success / total if total else 0.0))
    error_rate = _get(
        metrics, "error_rate_pct", default=(errors / total * 100.0 if total else 0.0)
    )
    degradation_measured = total >= 60 and bool(
        _get(metrics, "degradation_measured", default=False)
    )
    slope = _get(metrics, "degradation_slope_pct_per_min", default=None)
    degradation_status = _get(metrics, "degradation_status", default="stable")
    if not degradation_measured and slope is not None and total >= 60:
        # Legacy RunMetrics had no flag, but a non-zero slope exists only after calculation.
        degradation_measured = bool(slope)
    latency = {
        key: (
            _get(metrics, f"{key}_ms", "max_latency_ms" if key == "max" else f"{key}_ms")
            if total
            else None
        )
        for key in ("p50", "p95", "p99", "max")
    }
    return {
        "operation": operation_identity(operation),
        "profile": {"name": profile_name, "type": profile_type},
        "run": {
            "id": run_id,
            "startedAt": started_at,
            "finishedAt": finished_at,
            "status": _run_status(events, status),
        },
        "metrics": {
            "totalRequests": total,
            "successRequests": success,
            "errorRequests": errors,
            "server5xxRequests": server_5xx,
            "actualRps": _get(metrics, "real_rps", default=0.0),
            "durationSec": _get(metrics, "duration_sec", default=0.0),
            "successRatePct": float(success_rate or 0.0) * 100.0,
            "errorRatePct": error_rate,
            "server5xxRatePct": server_5xx / total * 100.0 if total else 0.0,
            "latencyMs": latency,
            "saturationPointConcurrency": _get(
                metrics, "saturation_point_concurrency", default=None
            ),
            "degradationSlopePctPerMin": slope if degradation_measured else None,
            "degradationStatus": degradation_status if degradation_measured else "not_measured",
        },
        "events": [dict(event) for event in events],
        "evidence": "measured",
    }


def record_from_run(run: Any, *, status: Optional[str] = None) -> dict[str, Any]:
    """Convert a stored ``LoadTestRun`` (model or dumped mapping) without raw results."""
    if hasattr(run, "model_dump"):
        run = run.model_dump(mode="json", exclude_none=True)
    if not isinstance(run, Mapping):
        raise LoadArtifactError("прогон для экспорта должен быть LoadTestRun или объектом")
    snapshot = run.get("config_snapshot") or {}
    profile_snapshot = snapshot.get("profile") or {}
    profile_type = profile_snapshot.get("type") or "unspecified"
    return profile_record(
        operation=str(run.get("operation") or ""),
        profile_name=str(run.get("profile_name") or ""),
        profile_type=str(profile_type),
        run_id=str(run.get("run_id") or ""),
        started_at=str(run.get("started_at") or ""),
        finished_at=run.get("finished_at"),
        metrics=run.get("metrics") or {},
        events=run.get("events") or [],
        status=status,
    )


def _validate(records: Sequence[Mapping[str, Any]]) -> None:
    from partest_atlas._payload import validate_load

    problems = validate_load({PAYLOAD_KEY: list(records)})
    if problems:
        raise LoadArtifactError("записи load.profile не прошли контракт: " + "; ".join(problems))


def _check_written(artifacts: Any, path: Path) -> None:
    problems = artifacts.validate(artifacts.read_strict(path), kind=KIND)
    if problems:
        raise LoadArtifactError("записанный load.profile не прошёл контракт: " + "; ".join(problems))


def write_load_profile(
    path: Path,
    records: Sequence[Mapping[str, Any]],
    *,
    scope: Any = None,
    collected_at: Any = None,
) -> Path:
    """Atomically replace the portable artifact with *records*."""
    artifacts = _atlas()
    _validate(records)
    path = Path(path)
    artifacts.write(
        path,
        KIND,
        {PAYLOAD_KEY: [dict(record) for record in records]},
        scope=scope,
        collector=COLLECTOR,
        collected_at=collected_at,
    )
    _check_written(artifacts, path)
    return path


def append_load_profile(
    path: Path,
    records: Sequence[Mapping[str, Any]],
    *,
    scope: Any = None,
    collected_at: Any = None,
    keep_runs: int = 0,
) -> Path:
    """Append measurements with exact-repeat deduplication and optional run retention."""
    artifacts = _atlas()
    _validate(records)
    path = Path(path)
    artifacts.append_records(
        path,
        KIND,
        PAYLOAD_KEY,
        [dict(record) for record in records],
        scope=scope,
        collector=COLLECTOR,
        collected_at=collected_at,
        keep_runs=keep_runs,
    )
    if records:
        _check_written(artifacts, path)
    return path


__all__ = [
    "COLLECTOR",
    "KIND",
    "LoadArtifactError",
    "PAYLOAD_KEY",
    "append_load_profile",
    "canonical_path",
    "operation_identity",
    "profile_record",
    "record_from_run",
    "write_load_profile",
]
