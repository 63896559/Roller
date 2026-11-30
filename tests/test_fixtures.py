"""Run the contributor fixtures end to end without Docker or network access.

``fixture_harness.py``, ``fixture_bench.py`` and ``fixture_sandbox.py`` are the
templates CONTRIBUTING.md points to. These tests fail when one of them stops
meeting its contract.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fixture_harness
from fixture_bench import FixtureBenchAdapter
from fixture_harness import CAPABILITIES, FixtureConfig, FixtureHarness
from fixture_sandbox import FixtureProvider

from roller.benches import BenchFormatError, binding_from_task_row, grading
from roller.benches.run_report import generate_bench_report
from roller.cli import main
from roller.collector import CollectionConfig, Collector
from roller.docker_runtime import DockerRuntime
from roller.harness_registry import HARNESSES
from roller.models import Task
from roller.sandbox import SandboxRun, SandboxTarget, route_sandbox_http
from roller.tasks import build_requests, load_tasks
from roller.usage import ZERO_USAGE


class HostRuntime(DockerRuntime):
    """A ``DockerRuntime`` whose container is a directory on this machine.

    ``run`` is the process boundary tests replace. Container paths are host
    paths, so the tests point every container path under ``root``, which each
    new container starts empty. ``fixture-agent`` is a scripted agent; every
    other command, the bench grader included, runs for real.
    """

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root

    def run(self, args, timeout=None):
        args = list(args)
        if args[0] == "run":
            shutil.rmtree(self.root, ignore_errors=True)
            (self.root / "workspace").mkdir(parents=True)
            return subprocess.CompletedProcess(args, 0, "container-id\n", "")
        if args[0] == "rm":
            return subprocess.CompletedProcess(args, 0, "", "")
        if args[0] == "cp":
            # One side is ``<container>:<path>``.
            source, target = (part.split(":", 1)[-1] for part in args[1:])
            if not Path(source).exists():
                return subprocess.CompletedProcess(args, 1, "", "no such file")
            shutil.copy(source, target)
            return subprocess.CompletedProcess(args, 0, "", "")
        assert args[0] == "exec", args
        index, workdir = 1, None
        while args[index].startswith("-"):
            if args[index] == "-w":
                workdir = args[index + 1]
            index += 2
        command = args[index + 1 :]
        if command[0] == "fixture-agent":
            return self.agent(command, workdir, timeout)
        return subprocess.run(
            command, cwd=workdir, capture_output=True, text=True, timeout=timeout
        )

    def agent(self, command, workdir, timeout):
        """Answer one message, writing answer.txt when the message asks for it."""

        journal, message = Path(command[4]), command[5]
        journal.parent.mkdir(parents=True, exist_ok=True)
        with journal.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps({"role": "user", "content": message, "timestamp": 1000})
                + "\n"
            )
            if message == "never finishes":
                raise subprocess.TimeoutExpired(command, timeout)
            if "answer.txt" in message:
                Path(workdir, "answer.txt").write_text("42", encoding="utf-8")
            reply = f"done: {message}"
            usage = {"prompt_tokens": 10, "completion_tokens": 2}
            handle.write(
                json.dumps(
                    {
                        "role": "assistant",
                        "content": reply,
                        "usage": usage,
                        "timestamp": 1001,
                    }
                )
                + "\n"
            )
        return subprocess.CompletedProcess(command, 0, reply, "")


class FixtureTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        container = self.root / "container"
        grader = container / "roller-bench"
        for patcher in (
            # A contributor's Harness is listed in HARNESSES instead.
            patch.dict(HARNESSES, {"fixture": CAPABILITIES}),
            patch.object(
                fixture_harness, "JOURNAL", str(container / "agent" / "journal.jsonl")
            ),
            patch.multiple(
                grading,
                GRADER_CONTAINER_DIR=str(grader),
                RUNNER_CONTAINER_PATH=str(grader / "_grade_runner.py"),
                TRANSCRIPT_CONTAINER_PATH=str(grader / "transcript.jsonl"),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        config = FixtureConfig(workspace_container_path=str(container / "workspace"))
        self.harness = lambda slot: FixtureHarness(config, slot, HostRuntime(container))

    def test_harness_fixture_produces_a_complete_sample(self) -> None:
        tasks = [
            Task("done", ("first", "second"), 0),
            Task("slow", ("first", "never finishes"), 1),
        ]
        run_dir = self.root / "run"
        done, slow = Collector(CollectionConfig(run_dir=run_dir), self.harness).collect(
            build_requests(tasks, ["provider/model"], 30)
        )

        self.assertEqual(done["status"], "ok")
        self.assertEqual(done["harness"], "fixture")
        self.assertEqual(done["trajectory"]["raw_schema"], "fixture-journal/v1")
        self.assertEqual(
            done["usage"],
            {**ZERO_USAGE, "input_tokens": 20, "output_tokens": 4}
            | {"total_tokens": 24, "request_count": 2},
        )
        sample = next(run_dir.glob("samples/*/00000000_done"))
        self.assertEqual(
            {path.name for path in sample.iterdir()},
            {"trace.jsonl", "trace_ACTF.json", "trace_SFT.json", "info.json"},
        )
        sft = json.loads((sample / "trace_SFT.json").read_text())
        self.assertEqual(
            [(m["role"], m["content"]) for m in sft["messages"][1:]],
            [
                ("user", "first"),
                ("assistant", "done: first"),
                ("user", "second"),
                ("assistant", "done: second"),
            ],
        )

        # A timeout keeps what the agent recorded and has no training export.
        self.assertEqual(slow["status"], "timeout")
        self.assertEqual(slow["usage"]["request_count"], 1)
        self.assertEqual(slow["trajectory"]["actf"], "trace_ACTF.json")
        self.assertIsNone(slow["trajectory"]["sft"])
        summary = json.loads((run_dir / "info.json").read_text())["summary"]
        self.assertEqual(summary["ok"], 1)
        self.assertEqual(summary["usage"]["total_tokens"], 36)

    def test_harness_fixture_runs_through_roller_collect(self) -> None:
        container = self.root / "container"

        class Runtime(HostRuntime):
            def __init__(self) -> None:
                super().__init__(container)

        tasks = self.root / "tasks.jsonl"
        tasks.write_text(json.dumps({"id": "done", "prompt": "first"}) + "\n")
        output = self.root / "runs"
        with (
            patch.object(fixture_harness, "DockerRuntime", Runtime),
            patch("roller.cli.collect._docker_preflight", return_value="sha256:image"),
            patch.dict("os.environ", {"FIXTURE_KEY": "key"}),
            self.assertRaises(SystemExit) as exit,
        ):
            main(
                [
                    "collect",
                    "--tasks",
                    str(tasks),
                    "--harness",
                    "fixture",
                    "--model",
                    "provider/model",
                    "--fixture-api-key-env",
                    "FIXTURE_KEY",
                    "--output",
                    str(output),
                    "--run-name",
                    "fixture",
                ]
            )

        self.assertEqual(exit.exception.code, 0)
        run_dir = output / "fixture"
        sample = json.loads(
            next(run_dir.glob("samples/*/00000000_done/info.json")).read_text()
        )
        self.assertEqual((sample["status"], sample["harness"]), ("ok", "fixture"))
        settings = {
            "docker_image": "roller-fixture:1.0.0",
            "api_base": "https://api.openai.com/v1",
            "api_key_env": "FIXTURE_KEY",
            "keep_thinking": True,
        }
        lock = json.loads((run_dir / "lock.json").read_text())
        self.assertEqual(
            lock["execution"]["fixture"],
            {**settings, "docker_image_digest": "sha256:image"},
        )
        info = json.loads((run_dir / "info.json").read_text())
        self.assertEqual(
            info["configuration"]["fixture"],
            {**settings, "docker_image_digest": "sha256:image"},
        )

    def test_bench_fixture_is_collected_graded_and_reported(self) -> None:
        bench_root = self.root / "bench"
        (bench_root / "tasks").mkdir(parents=True)
        for task_id, prompt, category in (
            ("write", "Write 42 to answer.txt.", "files"),
            ("chat", "Say hello.", "chat"),
        ):
            (bench_root / "tasks" / f"{task_id}.json").write_text(
                json.dumps(
                    {
                        "id": task_id,
                        "prompt": prompt,
                        "category": category,
                        "timeout_seconds": 30,
                    }
                ),
                encoding="utf-8",
            )
        adapter = FixtureBenchAdapter()

        def ids(**selection):
            return [row["id"] for row in adapter.load(bench_root, **selection)]

        self.assertEqual(ids(), ["chat", "write"])
        self.assertEqual(ids(categories=["files"]), ["write"])
        self.assertEqual(ids(task_ids=["chat"]), ["chat"])
        rows = adapter.load(bench_root, timeout_multiplier=2)
        self.assertEqual([row["timeout_seconds"] for row in rows], [60, 60])
        with self.assertRaisesRegex(BenchFormatError, "no variants"):
            adapter.load(bench_root, variant="hard")

        # The rows go through the task loader and the collector the way
        # `roller collect --bench` sends them, with the bench's grader around
        # the Harness.
        tasks_path = self.root / "tasks.jsonl"
        tasks_path.write_text(
            "".join(json.dumps(row) + "\n" for row in adapter.load(bench_root)),
            encoding="utf-8",
        )
        requests = build_requests(load_tasks(tasks_path), ["provider/model"], 60)

        def graded_harness(slot, request):
            binding = binding_from_task_row(dict(request.task.raw))
            return adapter.wrap_harness(self.harness(slot), binding)

        run_dir = self.root / "run"
        results = Collector(CollectionConfig(run_dir=run_dir), graded_harness).collect(
            requests
        )

        self.assertEqual([result["status"] for result in results], ["ok", "ok"])
        score = json.loads(
            next(run_dir.glob("samples/*/*_write/score.json")).read_text()
        )
        self.assertIsNone(score["error"])
        # The grader saw the workspace the agent wrote and its two-row journal.
        self.assertEqual(score["scores"], {"overall_score": 1.0, "transcript_rows": 2})
        label, report, _ = generate_bench_report(run_dir)
        self.assertEqual(label, "fixture-bench")
        self.assertEqual((report["task_count"], report["scored_count"]), (2, 2))
        self.assertEqual(report["average"], 0.5)
        self.assertEqual(
            {name: entry["average"] for name, entry in report["categories"].items()},
            {"chat": 0.0, "files": 1.0},
        )


def test_sandbox_fixture_runs_through_the_sandbox_lifecycle(tmp_path: Path):
    provider = FixtureProvider()
    target = SandboxTarget(
        "fixture", "bench-runtime", provider.resolve("bench-runtime")
    )
    run = SandboxRun(tmp_path, target, provider)

    box = run.create("attempt-1", 60, 10)
    assert box.version == "bench-runtime-1"
    assert box.run(["true"], timeout=5).returncode == 0
    assert box.spawn(["sleep", "1"], log_path=tmp_path / "spawn.log").wait() == 0
    # Without the optional route_http the box calls the model endpoint itself.
    base, key, relay = "https://model.example/v1", "key", "https://relay.example/v1"
    assert route_sandbox_http(box, base, key, 5) == (base, key)
    box.route_http = lambda base, key, timeout: relay
    assert route_sandbox_http(box, base, key, 5) == (relay, "sandbox-relay")
    upload = tmp_path / "input.txt"
    upload.write_text("payload", encoding="utf-8")
    box.upload(upload, "/roller/input.txt", timeout=5)
    box.download("/roller/input.txt", tmp_path / "copy.txt", timeout=5)
    assert (tmp_path / "copy.txt").read_text(encoding="utf-8") == "payload"

    # The run records each instance until it is closed, so a stopped run can
    # release what it left behind.
    receipt = tmp_path / ".sandbox-resources" / "attempt-1.json"
    assert json.loads(receipt.read_text(encoding="utf-8"))["instance_id"] == (
        "bench-runtime/attempt-1"
    )
    run.close("attempt-1", box)
    assert box.closed and not receipt.exists()
    run.create("attempt-2", 60, 10)
    run.cleanup()
    assert provider.removed == ["bench-runtime/attempt-2"]
