"""The commit the service can offer a launch. A git failure is an empty string."""

from __future__ import annotations

import subprocess
from pathlib import Path


def service_base_commit(cwd: Path | None = None) -> str:
    """`git rev-parse HEAD` in the working directory, or empty when git fails.

    The launch stores the string the client sends. This read never raises.
    """
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd if cwd is not None else Path.cwd(),
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except OSError, subprocess.SubprocessError:
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()
