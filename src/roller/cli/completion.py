"""Shell completion for the Roller CLI.

The public ``roller completion <shell>`` command prints a self-contained
script with the top-level subcommands embedded. Deeper completion is delegated
to a hidden ``roller _complete`` command that reads the argparse tree, so the
fixed choices (``--harness``, ``--bench``, ``--format``) follow the parser
instead of being copied into the scripts. No runtime dependency is added.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

SHELLS = ("bash", "zsh", "fish")
_HIDDEN_COMMANDS = frozenset({"_complete"})


def _parser() -> argparse.ArgumentParser:
    # Imported lazily: parser.py builds the whole CLI tree.
    from roller.cli.parser import _build_parser

    return _build_parser()


def _subcommands(parser: argparse.ArgumentParser) -> argparse._SubParsersAction | None:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def visible_subcommands(parser: argparse.ArgumentParser | None = None) -> list[str]:
    """Top-level command names, excluding the hidden completion helper."""
    action = _subcommands(parser or _parser())
    if action is None:
        return []
    return [name for name in action.choices if name not in _HIDDEN_COMMANDS]


def _option_strings(parser: argparse.ArgumentParser) -> list[str]:
    options: list[str] = []
    for action in parser._actions:
        options.extend(
            option for option in action.option_strings if option.startswith("-")
        )
    return sorted(set(options))


def _action_for(parser: argparse.ArgumentParser, token: str) -> argparse.Action | None:
    for action in parser._actions:
        if token in action.option_strings:
            return action
    return None


def _positional_actions(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    return [
        action
        for action in parser._actions
        if not action.option_strings
        and not isinstance(action, argparse._SubParsersAction)
    ]


def candidates(words: Sequence[str], current: str) -> list[str]:
    """Completion candidates for ``words`` (context) and ``current`` (typed word)."""
    parser = _parser()
    commands = _subcommands(parser)
    if not words:
        return [*visible_subcommands(parser), *_option_strings(parser)]
    if commands is None or words[0] not in commands.choices:
        return []

    subparser = commands.choices[words[0]]
    if words[0] == "bench" and len(words) == 1:
        nested = _subcommands(subparser)
        if nested is not None:
            return list(nested.choices)

    for word in reversed(words[1:]):
        action = _action_for(subparser, word)
        if action is not None and action.choices:
            return [str(choice) for choice in action.choices]

    if current.startswith("-"):
        return _option_strings(subparser)

    # Positional arguments with fixed choices (e.g. `roller completion <shell>`)
    # must be offered as well; otherwise Tab stays empty for those commands.
    supplied = sum(1 for word in words[1:] if not word.startswith("-"))
    positionals = _positional_actions(subparser)
    if supplied < len(positionals) and positionals[supplied].choices:
        return [str(choice) for choice in positionals[supplied].choices]

    if len(words) == 1:
        nested = _subcommands(subparser)
        result = list(nested.choices) if nested is not None else []
        return [*result, *_option_strings(subparser)]
    return []


def script(shell: str, prog: str = "roller") -> str:
    """Return the shell integration script for ``shell``."""
    if shell not in SHELLS:
        raise ValueError(f"unsupported shell: {shell}")
    subcommands = visible_subcommands()
    subcommands_text = " ".join(subcommands)
    if shell == "bash":
        return f"""# Load with: eval \"$({prog} completion bash)\"
_{prog}_completion() {{
    local cur="${{COMP_WORDS[COMP_CWORD]}}"
    local subs="{subcommands_text}"
    local top_opts="--version -h --help"
    if (( COMP_CWORD <= 1 )); then
        COMPREPLY=( $(compgen -W "${{subs}} ${{top_opts}}" -- "${{cur}}") )
        return
    fi
    local deeper
    deeper=$({prog} _complete bash -- "${{COMP_WORDS[@]:1:COMP_CWORD-1}}" "${{cur}}")
    COMPREPLY=( $(compgen -W "${{deeper}}" -- "${{cur}}") )
}}
complete -F _{prog}_completion {prog}
"""
    if shell == "zsh":
        return f"""#compdef {prog}
# Load with: eval \"$({prog} completion zsh)\"
_{prog}_completion() {{
    local -a candidates
    local -a subs=({subcommands_text})
    local -a top_opts=(--version -h --help)
    if (( CURRENT <= 2 )); then
        candidates=( ${{subs}} ${{top_opts}} )
    else
        candidates=( ${{(f)\"$({prog} _complete zsh -- ${{words[2,$CURRENT-1]}} ${{words[$CURRENT]}})\"}} )
    fi
    compadd -- ${{candidates}}
}}
compdef _{prog}_completion {prog}
"""
    return f"""# Load with: {prog} completion fish > ~/.config/fish/completions/{prog}.fish
set -l {prog}_subs {subcommands_text}
complete -c {prog} -f
complete -c {prog} -n '__fish_use_subcommand' -a \"${prog}_subs\"
complete -c {prog} -n '__fish_use_subcommand' -l version -d 'show the Roller version'
complete -c {prog} -f -a \"({prog} _complete fish -- (commandline -opc)[2..-1] (commandline -ct))\"
"""


def _completion_script(args: argparse.Namespace) -> int:
    print(script(args.shell))
    return 0


def _complete(args: argparse.Namespace) -> int:
    words = list(args.words)
    current = words[-1] if words else ""
    for candidate in candidates(words[:-1], current):
        print(candidate)
    return 0
