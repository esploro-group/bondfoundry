"""Console-script entry points for the fastworker processes.

- ``bondfoundry-control-plane`` — runs the fastworker control plane
  (process discovery + task queue) with the BondFoundry task module
  pre-imported so tasks register at startup.
- ``bondfoundry-worker`` — runs a single worker subprocess.

Both delegate to fastworker's own CLI via ``subprocess.run`` so we
stay forward-compatible with fastworker's argument surface.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import NoReturn

TASK_MODULE = "bondfoundry.workers.tasks"

# fastworker ships a ``fastworker`` console script but no ``__main__`` module, so
# ``python -m fastworker`` fails. Call its CLI entry point with this interpreter.
FASTWORKER_CLI = [sys.executable, "-c", "from fastworker.cli import main; main()"]


def control_plane() -> NoReturn:
    """Run ``fastworker control-plane`` with BondFoundry tasks registered."""
    discovery = os.environ.get("BONDFOUNDRY_FASTWORKER_CONTROL_PLANE", "tcp://0.0.0.0:6000")

    # Optional HA: when DATABASE_URL is set + BONDFOUNDRY_LEADER_ELECTION=true,
    # block on a Postgres advisory lock so only one control plane serves.
    if os.environ.get("BONDFOUNDRY_LEADER_ELECTION", "false").lower() == "true":
        from bondfoundry_authlib.secret_files import read_secret

        database_url = read_secret("DATABASE_URL")
        if not database_url:
            raise RuntimeError(
                "BONDFOUNDRY_LEADER_ELECTION=true requires DATABASE_URL (or DATABASE_URL_FILE)"
            )
        from .leader_lock import acquire_leader_lock

        acquire_leader_lock(database_url)
    cmd = [
        *FASTWORKER_CLI,
        "control-plane",
        "--task-modules",
        TASK_MODULE,
        "--discovery-address",
        discovery,
    ]
    sys.exit(subprocess.run(cmd, check=False).returncode)


def worker() -> NoReturn:
    """Run a fastworker subworker."""
    discovery = os.environ.get("BONDFOUNDRY_FASTWORKER_CONTROL_PLANE", "tcp://localhost:6000")
    cmd = [
        *FASTWORKER_CLI,
        "worker",
        "--task-modules",
        TASK_MODULE,
        "--discovery-address",
        discovery,
    ]
    sys.exit(subprocess.run(cmd, check=False).returncode)
