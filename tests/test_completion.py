from __future__ import annotations

import pytest

from roller.benches import list_benches
from roller.cli import _build_parser
from roller.cli.completion import SHELLS, candidates, script, visible_subcommands
from roller.harness_registry import HARNESSES


def test_generated_script_names_every_subcommand() -> None:
    subcommands = visible_subcommands()
    assert "collect" in subcommands
    assert "completion" in subcommands
    assert "_complete" not in subcommands

    for shell in SHELLS:
        text = script(shell)
        for name in subcommands:
            assert name in text, f"{shell} script is missing {name}"
        assert "_complete" in text
        assert f"roller completion {shell}" in text

    bash_script = script("bash")
    # The current word is passed separately; including it in the context would
    # break positional-argument completion (e.g. `roller completion <shell>`).
    assert "${COMP_WORDS[@]:1:COMP_CWORD-1}" in bash_script


def test_candidates_at_top_level() -> None:
    top = candidates([], "")
    assert set(visible_subcommands()) <= set(top)
    assert "--version" in top


def test_candidates_bench_subcommands() -> None:
    assert set(candidates(["bench"], "")) >= {"list", "run", "export", "report"}


def test_candidates_fixed_choices_come_from_the_parser() -> None:
    assert set(candidates(["collect", "--harness"], "")) == set(HARNESSES)
    assert set(candidates(["collect", "--bench"], "")) == {
        adapter.name for adapter in list_benches()
    }
    assert set(candidates(["export", "--format"], "")) == {
        "atif",
        "hf",
        "sft",
        "tokens",
        "xtuner",
    }


def test_candidates_positional_choices() -> None:
    assert set(candidates(["completion"], "")) == set(SHELLS)
    assert candidates(["completion", "bash"], "") == []


def test_candidates_options_and_unknown_command() -> None:
    assert "--dry-run" in candidates(["collect"], "--")
    assert candidates(["does-not-exist"], "") == []


def test_parser_accepts_public_and_hidden_completion_commands() -> None:
    parser = _build_parser()
    assert parser.parse_args(["completion", "zsh"]).shell == "zsh"
    args = parser.parse_args(["_complete", "bash", "--", "collect"])
    assert args.words == ["collect"]


def test_script_rejects_unknown_shell() -> None:
    with pytest.raises(ValueError, match="unsupported shell"):
        script("powershell")
