"""Check Kubernetes environment names without importing every workspace service."""

import ast
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
KUBERNETES = ROOT / "deploy/kubernetes"
KUBERNETES_BASE = KUBERNETES / "base"


def _keyword(call: ast.expr | None, name: str) -> str | None:
    if isinstance(call, ast.Call):
        for arg in call.keywords:
            if arg.arg == name and isinstance(arg.value, ast.Constant):
                return arg.value.value
    return None


def _settings_names(cls: ast.ClassDef, *, secrets_only: bool = False) -> set[str]:
    prefix = ""
    for item in cls.body:
        if isinstance(item, ast.Assign) and ast.unparse(item.targets[0]) == "model_config":
            prefix = _keyword(item.value, "env_prefix") or ""

    # A validation alias replaces the entire case-insensitive Pydantic field name.
    # SecretStr fields (secrets_only) also accept <NAME>_FILE.
    return {
        _keyword(field.value, "validation_alias") or (prefix + field.target.id).upper()
        for field in cls.body
        if isinstance(field, ast.AnnAssign)
        and isinstance(field.target, ast.Name)
        and (not secrets_only or "SecretStr" in ast.unparse(field.annotation))
    }


def _service_env_names() -> set[str]:
    names: set[str] = set()
    secrets: set[str] = set()
    for path in (ROOT / "packages").glob("*/src/**/*.py"):
        source = path.read_text()
        if not any(
            token in source for token in ("BaseSettings", "os.environ", "os.getenv", "read_secret")
        ):
            continue
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ClassDef) and any(
                ast.unparse(base) == "BaseSettings" for base in node.bases
            ):
                names.update(_settings_names(node))
                secrets.update(_settings_names(node, secrets_only=True))
            if (
                isinstance(node, ast.Call)
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and ast.unparse(node.func) == "read_secret"
            ):
                secrets.add(node.args[0].value)
            if (
                isinstance(node, ast.Call)
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and ast.unparse(node.func) in {"os.environ.get", "os.getenv"}
            ):
                names.add(node.args[0].value)
    return names | secrets | {name + "_FILE" for name in secrets}


def _container_env(path: Path) -> list[dict[str, str]]:
    env: list[dict[str, str]] = []
    for doc in yaml.safe_load_all(path.read_text()):
        if doc and doc.get("kind") in {"Deployment", "Job"}:
            for container in doc["spec"]["template"]["spec"]["containers"]:
                env.extend(container.get("env", []))
    return env


def test_base_ships_no_secret() -> None:
    """``kubectl apply -k deploy/kubernetes/base/`` must not create placeholder credentials."""
    resources = yaml.safe_load((KUBERNETES_BASE / "kustomization.yaml").read_text())["resources"]
    for resource in resources:
        for doc in yaml.safe_load_all((KUBERNETES_BASE / resource).read_text()):
            assert not doc or doc.get("kind") != "Secret", resource
    assert not (KUBERNETES_BASE / "secret.yaml").exists()


def test_kubernetes_env_names() -> None:
    allowed = _service_env_names()
    config = yaml.safe_load((KUBERNETES_BASE / "configmap.yaml").read_text())["data"]
    assert config.keys() <= allowed, config.keys() - allowed
    assert config["BONDFOUNDRY_ENV"] == "prod"

    # The example Secret generator only names keys the services read.
    local = yaml.safe_load((KUBERNETES / "examples/secrets/local/kustomization.yaml").read_text())
    keys = {item.split("=", 1)[0] for gen in local["secretGenerator"] for item in gen["files"]}
    assert keys <= allowed, keys - allowed

    for name in ("api-deployment.yaml", "worker-deployment.yaml", "migration-job.yaml"):
        env = _container_env(KUBERNETES_BASE / name)
        names = {item["name"] for item in env}
        assert names <= allowed, (name, names - allowed)
        # Secrets arrive as mounted files, never as plain variables.
        assert "DATABASE_URL_FILE" in names, name
        assert not any("valueFrom" in item for item in env), name

    for overlay, expected in (("production", "prod"), ("staging", "staging")):
        path = KUBERNETES / "overlays" / overlay / "kustomization.yaml"
        generators = yaml.safe_load(path.read_text())["configMapGenerator"]
        literals = dict(item.split("=", 1) for gen in generators for item in gen["literals"])
        assert literals.keys() <= allowed, (overlay, literals.keys() - allowed)
        assert literals["BONDFOUNDRY_ENV"] == expected
