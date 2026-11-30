"""The smallest bench adapter that meets "Adding a Bench adapter" in CONTRIBUTING.md.

Copy this file to ``src/roller/benches/<name>.py`` and work through the
``CHANGE`` comments. ``tests/test_fixtures.py`` loads a synthetic bench root
with it, collects the tasks with the fixture Harness and builds the report.

The fixture bench is a directory with one JSON file per task under ``tasks/``:
``{"id": ..., "prompt": ..., "category": ..., "timeout_seconds": ...}``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from roller.benches.base import BenchAdapter, BenchBinding, BenchFormatError, GradeSpec

# CHANGE: your grader. It runs inside the task's container after the agent's
# last turn and before teardown, so it sees the workspace the agent left. It
# returns a dict whose "overall_score" is the score; other keys are kept.
GRADER = """\
import os


def grade(transcript, workspace_path):
    answer = os.path.join(workspace_path, "answer.txt")
    return {
        "overall_score": 1.0 if os.path.exists(answer) else 0.0,
        "transcript_rows": len(transcript),
    }
"""


class FixtureBenchAdapter(BenchAdapter):
    name = "fixture-bench"  # CHANGE: the --bench value and the key in BENCHES
    description = "One JSON task per file under tasks/"  # CHANGE

    def load(
        self,
        root: Path,
        *,
        categories: list[str] | None = None,
        task_ids: list[str] | None = None,
        variant: str | None = None,
        timeout_multiplier: float = 1.0,
    ) -> list[dict[str, Any]]:
        # CHANGE: set variants and default_variant on the class if your bench
        # has conditions, and honour the variant here.
        if variant is not None:
            raise BenchFormatError(f"{self.name}: this bench has no variants")
        rows = []
        # CHANGE: read your bench's own layout under root.
        for path in sorted(root.glob("tasks/*.json")):
            task = json.loads(path.read_text(encoding="utf-8"))
            # The selection is the adapter's to apply.
            if task_ids and task["id"] not in task_ids:
                continue
            if categories and task.get("category") not in categories:
                continue
            binding = BenchBinding(
                name=self.name,
                category=task.get("category"),
                # CHANGE: env_names=(...) for variables your grader cannot run
                # without, such as a judge key; Roller checks them up front.
                grade=GradeSpec(code=GRADER),
            )
            rows.append(
                {
                    "schema_version": "roller.task/v1",
                    "id": task["id"],
                    "prompt": task["prompt"],
                    "timeout_seconds": max(
                        1, math.ceil(task["timeout_seconds"] * timeout_multiplier)
                    ),
                    "bench": binding.as_dict(),
                }
            )
        return rows
