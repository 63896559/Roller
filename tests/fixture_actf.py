"""The ACTF converter and usage extractor of the fixture Harness.

Copy this file to ``src/roller/actf/<name>.py``. A Harness module must not
import ``roller.actf``; it reaches these two functions by name through
``convert_native_trace`` and ``extract_native_usage`` in
``roller.harness_registry``.

The fixture agent's journal has one JSON object per line: ``role``,
``content`` (text), ``timestamp``, and on assistant rows ``usage`` with
``prompt_tokens`` and ``completion_tokens``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from roller.actf import openclaw_events_to_actf
from roller.storage import atomic_write_json
from roller.usage import ZERO_USAGE


def read_fixture_events(source: Path) -> list[dict[str, Any]]:
    # CHANGE: parse your agent's native trace.
    lines = source.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def convert_fixture_trace(
    source: Path, destination: Path, *, keep_thinking: bool = True
) -> dict[str, Any]:
    """Write ACTF from the native trace and return it."""

    rows = []
    for event in read_fixture_events(source):
        # CHANGE: map each native event to the message rows that
        # openclaw_events_to_actf reads; src/roller/actf/hermes.py also maps
        # tool calls, tool results and images.
        message = {"role": event["role"], "content": event["content"]}
        if event["role"] == "assistant":
            usage = event.get("usage", {})
            message["content"] = [{"type": "text", "text": event["content"]}]
            message["usage"] = {
                "input": usage.get("prompt_tokens", 0),
                "output": usage.get("completion_tokens", 0),
            }
            message["stopReason"] = event.get("finish_reason", "stop")
        rows.append(
            {"type": "message", "timestamp": event["timestamp"], "message": message}
        )
    trajectory = openclaw_events_to_actf(rows, keep_thinking=keep_thinking)
    atomic_write_json(destination, trajectory)
    return trajectory


def extract_fixture_usage(source: Path) -> dict[str, int]:
    """Return the seven ZERO_USAGE totals; the run summary adds them up."""

    totals = dict(ZERO_USAGE)
    for event in read_fixture_events(source):
        # CHANGE: read the token counts your agent records per model call.
        if event["role"] == "assistant":
            usage = event.get("usage", {})
            totals["request_count"] += 1
            totals["input_tokens"] += usage.get("prompt_tokens", 0)
            totals["output_tokens"] += usage.get("completion_tokens", 0)
    totals["total_tokens"] = totals["input_tokens"] + totals["output_tokens"]
    return totals
