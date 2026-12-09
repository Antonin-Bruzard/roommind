"""Checks on the fork workflows (SECURITY.md S22, ARCHITECTURE.md A19).

Every active fork workflow must pin each action by a full commit SHA, declare
minimal read-only permissions, and never use ``pull_request_target``. The only
write permission allowed is ``contents: write`` on the ``publish`` job of
``fork-release.yml``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
SHA_PINNED = re.compile(r"^[^@]+@[0-9a-f]{40}$")


def _workflow_files() -> list[Path]:
    files = sorted(WORKFLOWS_DIR.glob("fork-*.yml")) + sorted(WORKFLOWS_DIR.glob("fork-*.yaml"))
    assert files, "no fork workflow found"
    return files


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{path.name}: not a mapping"
    return data


def _trigger_names(data: dict[str, Any]) -> set[str]:
    # PyYAML resolves the bare ``on`` key to boolean True (YAML 1.1).
    value = data.get("on", data.get(True))
    if isinstance(value, dict):
        return {key for key in value if isinstance(key, str)}
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {item for item in value if isinstance(item, str)}
    return set()


def _iter_uses(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "uses" and isinstance(value, str):
                yield value
            else:
                yield from _iter_uses(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_uses(item)


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_actions_are_pinned_by_sha(path: Path) -> None:
    for ref in _iter_uses(_load(path)):
        assert SHA_PINNED.match(ref), f"{path.name}: action not pinned by SHA: {ref}"


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_top_level_permissions_are_read_only(path: Path) -> None:
    data = _load(path)
    assert data.get("permissions") == {"contents": "read"}, (
        f"{path.name}: top-level permissions must be exactly contents: read"
    )


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_every_job_declares_permissions(path: Path) -> None:
    jobs = _load(path).get("jobs") or {}
    assert jobs, f"{path.name}: no job"
    for job_id, job in jobs.items():
        assert isinstance(job, dict), f"{path.name}:{job_id}: job is not a mapping"
        assert job.get("permissions") is not None, f"{path.name}:{job_id}: missing permissions block"


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_write_permissions_are_minimal(path: Path) -> None:
    jobs = _load(path).get("jobs") or {}
    for job_id, job in jobs.items():
        permissions = job.get("permissions") or {}
        for scope, value in permissions.items():
            if isinstance(value, str) and value.endswith("write"):
                allowed = path.name == "fork-release.yml" and job_id == "publish" and scope == "contents"
                assert allowed, f"{path.name}:{job_id}: disallowed permission {scope}: {value}"


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_no_pull_request_target(path: Path) -> None:
    assert "pull_request_target" not in _trigger_names(_load(path)), f"{path.name}: pull_request_target is not allowed"


def test_publish_job_only_downloads_the_artifact() -> None:
    path = WORKFLOWS_DIR / "fork-release.yml"
    if not path.exists():
        pytest.skip("no fork-release.yml")
    publish = (_load(path).get("jobs") or {}).get("publish")
    assert isinstance(publish, dict), "fork-release.yml: missing publish job"
    refs = [
        step["uses"]
        for step in publish.get("steps") or []
        if isinstance(step, dict) and isinstance(step.get("uses"), str)
    ]
    assert refs, "fork-release.yml:publish: must download the artifact"
    for ref in refs:
        action = ref.split("@", 1)[0]
        assert action == "actions/download-artifact", (
            f"fork-release.yml:publish: only actions/download-artifact is allowed, found {action}"
        )
