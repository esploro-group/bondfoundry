"""Static checks that the images, compose file and Kubernetes manifests stay hardened.

Every image runs as a fixed numeric non-root user and fits a read-only root filesystem
(#59). ``scripts/smoke/images.sh`` proves it against built images in the docker-build CI
job; these tests catch a regression in the normal test run, without Docker.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
PYTHON_IMAGES = ["Dockerfile.engine", "Dockerfile.agent", "Dockerfile.mcp"]
ALL_IMAGES = [*PYTHON_IMAGES, "Dockerfile.web", "Dockerfile.worker"]
# Third-party images in docker-compose.yml that manage their own users.
THIRD_PARTY_SERVICES = {"postgres", "jaeger"}
NUMERIC_NON_ROOT = re.compile(r"^(?!0+(?::|$))\d+(?::\d+)?$")


def _final_stage(dockerfile: str) -> list[str]:
    lines = (REPO_ROOT / dockerfile).read_text().splitlines()
    starts = [i for i, line in enumerate(lines) if line.upper().startswith("FROM ")]
    return lines[starts[-1] :]


def _user(dockerfile: str) -> str | None:
    users = [
        line.split(None, 1)[1].strip()
        for line in _final_stage(dockerfile)
        if line.startswith("USER ")
    ]
    return users[-1] if users else None


@pytest.mark.parametrize("dockerfile", ALL_IMAGES)
def test_image_runs_as_numeric_non_root_user(dockerfile: str) -> None:
    if dockerfile == "Dockerfile.web":
        # nginxinc/nginx-unprivileged sets USER 101 itself; the stage must not reset it.
        assert "nginx-unprivileged" in _final_stage(dockerfile)[0]
        assert _user(dockerfile) is None
        return
    user = _user(dockerfile)
    assert user is not None and NUMERIC_NON_ROOT.match(user), f"{dockerfile}: USER {user!r}"


@pytest.mark.parametrize("dockerfile", PYTHON_IMAGES)
def test_python_images_share_uid_and_drop_build_tools(dockerfile: str) -> None:
    assert _user(dockerfile) == "1000:1000"
    stage = "\n".join(_final_stage(dockerfile))
    assert "uv sync" not in stage and "pip install" not in stage
    assert "pip uninstall" in stage
    assert "COPY --from=build /app /app" in stage


def _compose_services() -> dict[str, dict[str, Any]]:
    data = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())
    return data["services"]


@pytest.mark.parametrize("service", sorted(set(_compose_services()) - THIRD_PARTY_SERVICES))
def test_compose_service_is_hardened(service: str) -> None:
    spec = _compose_services()[service]
    assert spec.get("read_only") is True
    assert "/tmp" in spec.get("tmpfs", [])
    assert spec.get("cap_drop") == ["ALL"]
    assert "no-new-privileges:true" in spec.get("security_opt", [])


@pytest.mark.parametrize(
    "manifest", ["api-deployment.yaml", "worker-deployment.yaml", "migration-job.yaml"]
)
def test_kubernetes_workloads_are_restricted(manifest: str) -> None:
    docs = yaml.safe_load_all((REPO_ROOT / "deploy" / "kubernetes" / "base" / manifest).read_text())
    workloads = [d for d in docs if d and d["kind"] in {"Deployment", "Job"}]
    assert workloads
    for workload in workloads:
        pod = workload["spec"]["template"]["spec"]
        assert pod["securityContext"]["runAsNonRoot"] is True
        assert pod["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}
        tmp_volumes = {v["name"] for v in pod["volumes"] if "emptyDir" in v}
        for container in pod["containers"]:
            ctx = container["securityContext"]
            assert ctx["runAsUser"] == 1000 and ctx["runAsGroup"] == 1000
            assert ctx["readOnlyRootFilesystem"] is True
            assert ctx["allowPrivilegeEscalation"] is False
            assert ctx["capabilities"]["drop"] == ["ALL"]
            mounts = {m["mountPath"]: m["name"] for m in container["volumeMounts"]}
            assert mounts.get("/tmp") in tmp_volumes
