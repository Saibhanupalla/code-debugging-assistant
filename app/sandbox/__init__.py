"""Isolated patch verification backends."""

from app.sandbox.adapter import DomainDockerSandbox
from app.sandbox.docker import DockerSandbox
from app.sandbox.models import CommandResult, ReasonCode, VerificationResult
from app.sandbox.protocol import Sandbox
from app.sandbox.runtime import container_cli

__all__ = [
    "CommandResult",
    "DockerSandbox",
    "DomainDockerSandbox",
    "ReasonCode",
    "Sandbox",
    "VerificationResult",
    "container_cli",
]
