"""Resolve the local container engine. OrbStack is the macOS default."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def orbstack_present() -> bool:
    """True when OrbStack appears to be installed on this machine."""
    if Path.home().joinpath(".orbstack").exists():
        return True
    return shutil.which("orb") is not None


def container_cli() -> list[str]:
    """Return the argv prefix used for sandbox `docker` commands.

    Local macOS runs target OrbStack's Docker-compatible context, not Docker
    Desktop. Linux CI keeps the default Docker CLI unless overridden.
    """
    binary = os.getenv("SANDBOX_DOCKER_BIN", "docker")
    override = os.getenv("SANDBOX_DOCKER_CONTEXT")
    if override is not None:
        context = override.strip()
        if context in {"", "default", "none", "-"}:
            return [binary]
        return [binary, "--context", context]
    if sys.platform == "darwin" or orbstack_present():
        return [binary, "--context", "orbstack"]
    return [binary]


def engine_unavailable_message(detail: object) -> str:
    if sys.platform == "darwin" or orbstack_present():
        return (
            "OrbStack is unavailable. Install and start OrbStack from "
            "https://orbstack.dev, then retry. Docker Desktop is not used. "
            f"Detail: {detail}"
        )
    return f"Container engine is unavailable: {detail}"
