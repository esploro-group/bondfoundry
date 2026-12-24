"""Read secrets from mounted files as well as from the environment.

Secret managers (Vault, AWS Secrets Manager, Azure Key Vault, GCP Secret
Manager, Kubernetes Secrets, Docker secrets) usually hand a secret to a
container as a file. Environment variables leak into ``docker inspect``,
crash dumps and process listings, so every BondFoundry secret ``NAME`` can
also be supplied as ``NAME_FILE``: the path of a file that holds the value.

Rules, shared by every secret:

- If ``NAME_FILE`` is set (non-empty), the file wins, even when ``NAME`` is
  also set. A warning names both variables (never the value) so the
  overlap is visible in the logs.
- A missing, unreadable, non-UTF-8 or empty file raises
  :class:`SecretFileError`. There is no silent fallback to ``NAME`` or to
  a default: a misconfigured mount must stop the service.
- Trailing ``\\n`` / ``\\r\\n`` characters are stripped, because
  ``echo value > file`` and most secret tools append one. Any other
  whitespace is kept as part of the value.
- An empty ``NAME_FILE=`` counts as unset, so ``.env`` templates that list
  the variable without a value behave as before.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path

logger = logging.getLogger("bondfoundry_authlib.secret_files")

FILE_SUFFIX = "_FILE"


class SecretFileError(RuntimeError):
    """A ``<NAME>_FILE`` variable points at a file that cannot be used."""


def secret_from_file(name: str, environ: Mapping[str, str] | None = None) -> str | None:
    """Return the value in the file ``<name>_FILE`` points at, or ``None``.

    ``None`` means ``<name>_FILE`` is unset or empty. Any problem reading a
    file that *is* named raises :class:`SecretFileError`; the message names
    the variable and the path, never the content.
    """
    env = os.environ if environ is None else environ
    file_var = name + FILE_SUFFIX
    raw_path = env.get(file_var, "").strip()
    if not raw_path:
        return None
    path = Path(raw_path)
    try:
        value = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise SecretFileError(f"{file_var} points at {path}, which does not exist") from exc
    except IsADirectoryError as exc:
        raise SecretFileError(f"{file_var} points at {path}, which is a directory") from exc
    except PermissionError as exc:
        raise SecretFileError(
            f"{file_var} points at {path}, which this process (uid {_uid()}) cannot read. "
            "BondFoundry images run as uid 1000; make the file readable by that user "
            "(for example with fsGroup: 1000 in Kubernetes)."
        ) from exc
    except UnicodeDecodeError as exc:
        raise SecretFileError(f"{file_var} points at {path}, which is not UTF-8 text") from exc
    except OSError as exc:
        raise SecretFileError(f"{file_var} points at {path}, which cannot be read: {exc}") from exc
    value = value.rstrip("\r\n")
    if not value:
        raise SecretFileError(f"{file_var} points at {path}, which is empty")
    if env.get(name):
        logger.warning("Both %s and %s are set; using %s", name, file_var, file_var)
    return value


def read_secret(name: str, default: str = "", environ: Mapping[str, str] | None = None) -> str:
    """Resolve the secret ``name`` from ``<name>_FILE`` or from ``name``.

    The file wins when both are set. ``default`` is returned only when
    neither variable is set; it is never used to paper over a bad file.
    """
    env = os.environ if environ is None else environ
    from_file = secret_from_file(name, env)
    if from_file is not None:
        return from_file
    return env.get(name, default)


def _uid() -> str:
    getuid = getattr(os, "getuid", None)
    return str(getuid()) if getuid is not None else "unknown"


__all__ = ["FILE_SUFFIX", "SecretFileError", "read_secret", "secret_from_file"]
