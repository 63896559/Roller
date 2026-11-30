"""The smallest sandbox provider that meets "Adding a sandbox provider" in CONTRIBUTING.md.

A provider lives in its own package and registers ``FixtureProvider`` under
the ``roller.sandbox_providers`` entry point. Copy this file into that package
and replace each ``CHANGE`` with a call to your provider's API; this fixture
keeps its files in a dict and runs nothing. ``tests/test_fixtures.py`` drives
it through ``SandboxRun``, the lifecycle Roller wraps around every box.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess


class FixtureProcess:
    """What ``Sandbox.spawn`` returns."""

    def wait(self, timeout: float | None = None) -> int:
        return 0  # CHANGE: wait for the background process, return its exit code

    def kill(self) -> None:
        pass  # CHANGE: stop the background process


class FixtureBox:
    """One running sandbox."""

    def __init__(self, version: str) -> None:
        # The version the box was created from; a box reporting another one
        # makes the Harness refuse it.
        self.version = version
        self.files: dict[str, bytes] = {}
        self.closed = False

    def run(
        self,
        argv: list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float,
    ) -> CompletedProcess[str]:
        # CHANGE: run argv in the box to completion.
        return CompletedProcess(argv, 0, " ".join(argv), "")

    def spawn(
        self,
        argv: list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        log_path: Path,
    ) -> FixtureProcess:
        # CHANGE: start argv in the background with its output in log_path.
        Path(log_path).write_text(" ".join(argv), encoding="utf-8")
        return FixtureProcess()

    def upload(
        self, source: Path, target: str, *, contents: bool = False, timeout: float
    ) -> None:
        # CHANGE: copy a host file or directory in; with contents, a directory's
        # contents rather than the directory itself.
        self.files[target] = Path(source).read_bytes()

    def download(
        self, source: str, target: Path, *, contents: bool = False, timeout: float
    ) -> None:
        # CHANGE: copy a box file or directory out to the collector.
        Path(target).write_bytes(self.files[source])

    def close(self) -> None:
        self.closed = True  # CHANGE: stop the box and everything it started

    # Optional: route_http(base, key, timeout) returns a base URL the box can
    # reach the model endpoint at, paired with the key "sandbox-relay".


class FixtureProvider:
    """The object the entry point names; Roller calls it with no arguments."""

    def __init__(self) -> None:
        self.removed: list[str] = []

    def resolve(self, template: str) -> str:
        # CHANGE: the template's stable version, recorded as provenance.
        return f"{template}-1"

    def create(
        self,
        template: str,
        version: str,
        *,
        name: str,
        lifetime: float,
        timeout: float,
        allocated: Callable[[str], None],
    ) -> FixtureBox:
        # CHANGE: start an instance of the template at that version. Report its
        # ID through allocated before waiting for it to be ready, so a run that
        # is stopped or crashes can still release it.
        allocated(f"{template}/{name}")
        return FixtureBox(version)

    def remove(self, instance_id: str) -> None:
        # CHANGE: release the instance; one that is already gone is not an error.
        self.removed.append(instance_id)
