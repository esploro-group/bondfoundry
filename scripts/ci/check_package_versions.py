from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def load_package_versions(root: Path) -> dict[str, str]:
    versions: dict[str, str] = {}
    package_files = sorted((root / "packages").glob("*/pyproject.toml"))
    if not package_files:
        raise ValueError("No packages/*/pyproject.toml files were found")

    for path in package_files:
        with path.open("rb") as file:
            data: dict[str, Any] = tomllib.load(file)
        project = data.get("project")
        if not isinstance(project, dict):
            raise ValueError(f"{path} is missing [project] metadata")
        name = project.get("name")
        version = project.get("version")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{path} is missing project.name")
        if not isinstance(version, str) or not version:
            raise ValueError(f"{path} is missing project.version")
        if name in versions:
            raise ValueError(f"Duplicate package name in packages/: {name}")
        versions[name] = version
    return versions


def find_version_mismatch(versions: dict[str, str]) -> list[str]:
    if not versions:
        return ["No package versions were found"]
    if len(set(versions.values())) <= 1:
        return []
    return [f"{name}: {version}" for name, version in sorted(versions.items())]


def main() -> int:
    try:
        versions = load_package_versions(ROOT)
    except (OSError, tomllib.TOMLDecodeError, ValueError) as exc:
        print(f"Package version check failed: {exc}", file=sys.stderr)
        return 1

    mismatch = find_version_mismatch(versions)
    if mismatch:
        print("All packages must use the same release version:", file=sys.stderr)
        for item in mismatch:
            print(f"  {item}", file=sys.stderr)
        return 1

    version = next(iter(versions.values()))
    print(f"All {len(versions)} packages use version {version}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
