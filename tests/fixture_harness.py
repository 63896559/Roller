"""The smallest Harness that meets "Adding a Harness" in CONTRIBUTING.md.

Copy this file to ``src/roller/harnesses/<name>.py`` and ``fixture_actf.py`` to
``src/roller/actf/<name>.py``, then work through the ``CHANGE`` comments. Code
without one is the contract and stays as it is. ``tests/test_fixtures.py`` runs
this Harness through collection and bench grading with a fake Docker runtime.

The agent runs in a Docker container: ``start`` creates it, ``send`` runs one
turn with ``docker exec``, ``finish`` copies the agent's journal out, converts
it and removes the container. Grading needs that live container between the
last turn and teardown, so the Harness is an ``InteractiveHarness`` even for
plain task lists, and its session exposes the attributes the bench grader reads.

Left out, and needed before a real task list works: task input files and the
``results/`` output directory (``docker_run_args`` and ``collect_outputs`` in
``src/roller/harnesses/container.py``), and the ``provenance`` block
(``build_provenance`` there).
"""

from __future__ import annotations

import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from roller.docker_runtime import DockerRuntime, remove_container
from roller.harness_registry import (
    HarnessCapabilities,
    convert_native_trace,
    extract_native_usage,
)
from roller.harnesses.base import InteractiveHarness, InteractiveSession, TurnResult
from roller.harnesses.container import error_text, host_api_key
from roller.models import HarnessResult, RunRequest

# CHANGE: this entry goes into HARNESSES in src/roller/harness_registry.py, with
# the paths of your converter and usage extractor in roller.actf.<name>.
CAPABILITIES = HarnessCapabilities(
    "Fixture Agent",
    trace_converter="fixture_actf:convert_fixture_trace",
    usage_extractor="fixture_actf:extract_fixture_usage",
)

# CHANGE: where your agent writes its native trace inside the container.
JOURNAL = "/roller/fixture/journal.jsonl"


@dataclass(frozen=True)
class FixtureConfig:
    # CHANGE: your image and the settings your agent takes. Each setting that
    # users choose also needs an OptionSpec in CLI_OPTIONS below.
    docker_image: str = "roller-fixture:1.0.0"
    api_base: str = "https://api.openai.com/v1"
    api_key_env: str = "OPENAI_API_KEY"
    keep_thinking: bool = True
    # `roller collect` replaces these three per task, so keep their names: a
    # task's own image, its workspace (where bench graders run), and the image
    # ID the preflight saw, for warn_if_image_changed in roller.docker_runtime.
    workspace_container_path: str = "/workspace"
    preflight_image_digest: str | None = None


# CHANGE: one OptionSpec from roller.option_specs per setting, each with a
# yaml_key, listed in HARNESS_CLI_OPTIONS in src/roller/harnesses/__init__.py.
CLI_OPTIONS = ()


class FixtureHarness(InteractiveHarness):
    name = "fixture"  # CHANGE: the --harness value and the key in HARNESSES

    def __init__(
        self,
        config: FixtureConfig,
        worker_slot: int,
        runtime: DockerRuntime | None = None,
    ) -> None:
        self.config, self.worker_slot = config, worker_slot
        # The bench grader runs its commands through ``harness.runtime``, and
        # tests pass a fake runtime here.
        self.runtime = runtime or DockerRuntime()

    def create_session(
        self,
        request: RunRequest,
        output_dir: Path,
        attempt: int,
        *,
        collect_outputs: bool = True,
    ) -> FixtureSession:
        return FixtureSession(self, request, output_dir, attempt)

    def run(self, request: RunRequest, output_dir: Path, attempt: int) -> HarnessResult:
        session = self.create_session(request, output_dir, attempt)
        started = time.monotonic()
        try:
            session.start()
            for prompt in request.task.prompts:
                elapsed = time.monotonic() - started
                session.send(prompt, request.timeout_seconds - elapsed)
        except subprocess.TimeoutExpired:
            return session.finish(
                "timeout", f"task exceeded {request.timeout_seconds}s"
            )
        except Exception as exc:
            return session.finish("error", str(exc))
        return session.finish("ok")


class FixtureSession(InteractiveSession):
    def __init__(
        self,
        harness: FixtureHarness,
        request: RunRequest,
        output_dir: Path,
        attempt: int,
    ) -> None:
        self.harness, self.request = harness, request
        self.output_dir, self.attempt = output_dir, attempt
        self.started = time.monotonic()
        # The bench grader reads these three: the container to grade in,
        # whether it is up, and the transcript it hands to the grader.
        self.container = f"roller-fixture-{uuid.uuid4().hex[:12]}"
        self.container_started = False
        self.transcript_container_path = JOURNAL

    def start(self) -> None:
        config = self.harness.config
        # CHANGE: the variables your agent reads its endpoint and key from.
        env = [
            ("FIXTURE_API_BASE", config.api_base),
            ("FIXTURE_API_KEY", host_api_key("Fixture Agent", config.api_key_env)),
        ]
        args = DockerRuntime.start_args(self.container, env=env)
        result = self.harness.runtime.run(
            [*args, config.docker_image, "sleep", "infinity"], timeout=120
        )
        if result.returncode != 0:
            raise RuntimeError(f"container start failed: {error_text(result)}")
        self.container_started = True

    def send(self, message: str, timeout_seconds: float) -> TurnResult:
        started = time.monotonic()
        # CHANGE: the command that runs one turn of your agent and appends it
        # to JOURNAL. A command that outlives timeout_seconds raises
        # subprocess.TimeoutExpired, which ends the rollout as a timeout.
        command = ["fixture-agent", "--model", self.request.model]
        command += ["--journal", JOURNAL, message]
        result = self.harness.runtime.exec(
            self.container,
            command,
            workdir=self.harness.config.workspace_container_path,
            timeout=timeout_seconds,
        )
        if result.returncode != 0:
            raise RuntimeError(f"agent failed: {error_text(result)}")
        return TurnResult(result.stdout, time.monotonic() - started)

    def finish(self, status: str, error: str | None = None) -> HarnessResult:
        runtime = self.harness.runtime
        # Retries reuse output_dir, so every file is named after the attempt.
        trace = self.output_dir / "rollout" / f"fixture.attempt-{self.attempt}.jsonl"
        trajectory = self.output_dir / "rollout" / f"actf.attempt-{self.attempt}.json"
        trace.parent.mkdir(parents=True, exist_ok=True)
        if self.container_started:
            runtime.copy_out(self.container, JOURNAL, trace, timeout=60)
            remove_container(runtime, self.container)
        elapsed = time.monotonic() - self.started
        if not trace.is_file():
            return HarnessResult.error_result(error or "no native trace", elapsed)
        keep_thinking = self.harness.config.keep_thinking
        name = self.harness.name
        convert_native_trace(name, trace, trajectory, keep_thinking=keep_thinking)
        return HarnessResult(
            status=status,
            error=error,
            elapsed_seconds=elapsed,
            usage=extract_native_usage(name, trace),
            trace_path=str(trace),
            trajectory_path=str(trajectory),
            metadata={
                # CHANGE: name and version of your agent's trace format.
                "raw_trace_schema": "fixture-journal/v1",
                "settings": {"keep_thinking": keep_thinking},
            },
        )
