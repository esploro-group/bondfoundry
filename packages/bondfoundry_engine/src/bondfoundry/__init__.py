"""BondFoundry - Open-source fixed-income post-trade and risk platform."""

import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

try:
    __version__ = version("bondfoundry-engine")
except PackageNotFoundError:
    # An uninstalled source checkout still has the distribution's pyproject.
    project = Path(__file__).resolve().parents[2] / "pyproject.toml"
    __version__ = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
