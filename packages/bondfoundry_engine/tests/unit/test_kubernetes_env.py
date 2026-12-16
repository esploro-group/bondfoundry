"""Check Kubernetes environment names without importing every workspace service."""

import ast
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
KUBERNETES = ROOT / "deploy/kubernetes"


def _keyword(call: ast.expr | None, name: str) -> str | None:
    if isinstance(call, ast.Call):
        for arg in call.keywords:
            if arg.arg == name and isinstance(arg.value, ast.Constant):
                return arg.value.value
    return None


def _settings_names(cls: ast.ClassDef) -> set[str]:
    prefix = ""
    for item in cls.body:
        if isinstance(item, ast.Assign) and ast.unparse(item.targets[0]) == "model_config":
            prefix = _keyword(item.value, "env_prefix") or ""

    # A validation alias replaces the entire case-insensitive Pydantic field name.
    return {
        _keyword(field.value, "validation_alias") or (prefix + field.target.id).upper()
        for field in cls.body
        if isinstance(field, ast.AnnAssign) and isinstance(field.target, ast.Name)
    }


def _service_env_names() -> set[str]:
    names: set[str] = set()
    for path in (ROOT / "packages").glob("*/src/**/*.py"):
        source = path.read_text()
        if not any(token in source for token in ("BaseSettings", "os.environ", "os.getenv")):
            continue
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ClassDef) and any(
                ast.unparse(base) == "BaseSettings" for base in node.bases
            ):
                names.update(_settings_names(node))
            if (
                isinstance(node, ast.Call)
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and ast.unparse(node.func) in {"os.environ.get", "os.getenv"}
            ):
                names.add(node.args[0].value)
    return names


def test_kubernetes_env_names() -> None:
    allowed = _service_env_names()
    config = yaml.safe_load((KUBERNETES / "configmap.yaml").read_text())["data"]
    secret = yaml.safe_load((KUBERNETES / "secret.yaml").read_text())["stringData"]
    assert config.keys() <= allowed, config.keys() - allowed
    assert secret.keys() <= allowed, secret.keys() - allowed
    assert config["BONDFOUNDRY_ENV"] == "prod"
    # The shipped placeholder must stay unusable: production rejects
    # session secrets shorter than 32 characters at startup.
    assert len(secret["BONDFOUNDRY_SESSION_SECRET"]) < 32

    for overlay, expected in (("production", "prod"), ("staging", "staging")):
        path = KUBERNETES / "overlays" / overlay / "kustomization.yaml"
        generators = yaml.safe_load(path.read_text())["configMapGenerator"]
        literals = dict(item.split("=", 1) for gen in generators for item in gen["literals"])
        assert literals.keys() <= allowed, (overlay, literals.keys() - allowed)
        assert literals["BONDFOUNDRY_ENV"] == expected
