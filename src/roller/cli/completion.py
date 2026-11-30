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


def _parser() -> argparse.ArgumentParser:
    # parser.py imports SHELLS from this module.
    from roller.cli.parser import _build_parser

    return _build_parser()


def _subcommands(parser: argparse.ArgumentParser) -> argparse._SubParsersAction | None:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def visible_subcommands() -> list[str]:
    """Top-level command names."""
    action = _subcommands(_parser())
    return list(action.choices) if action is not None else []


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
    if token.startswith("--") and parser.allow_abbrev:
        matches = parser._get_option_tuples(token)
        if len(matches) == 1:
            return matches[0][0]
    return None


def _positional_choices(parser: argparse.ArgumentParser) -> list[str]:
    for action in parser._actions:
        if not action.option_strings and action.choices:
            return [str(choice) for choice in action.choices]
    return []


def candidates(words: Sequence[str], current: str) -> list[str]:
    """Completion candidates for ``words`` (context) and ``current`` (typed word)."""
    parser = _parser()
    while words and (commands := _subcommands(parser)) is not None:
        if words[0] == "--":
            words = words[1:]
            if not words:
                return list(commands.choices)
        if words[0] not in commands.choices:
            return []
        parser = commands.choices[words[0]]
        words = words[1:]

    if "--" in words:
        return _positional_choices(parser) if len(words) == 1 else []
    if current.startswith("-"):
        option, separator, _ = current.partition("=")
        if separator:
            action = _action_for(parser, option)
            return (
                [f"{option}={choice}" for choice in action.choices]
                if action is not None and action.choices
                else []
            )
        return _option_strings(parser)
    if words:
        action = _action_for(parser, words[-1])
        return (
            [str(choice) for choice in action.choices]
            if action is not None and action.choices
            else []
        )
    return _positional_choices(parser)


def script(shell: str) -> str:
    """Return the shell integration script for ``shell``."""
    if shell not in SHELLS:
        raise ValueError(f"unsupported shell: {shell}")
    subcommands_text = " ".join(visible_subcommands())
    if shell == "bash":
        return f"""# Load with: eval "$(roller completion bash)"
_roller_completion() {{
    local cur="${{COMP_WORDS[COMP_CWORD]}}"
    local subs="{subcommands_text}"
    local top_opts="--version -h --help"
    if (( COMP_CWORD <= 1 )); then
        COMPREPLY=( $(compgen -W "${{subs}} ${{top_opts}}" -- "${{cur}}") )
        return
    fi
    local -a context=("${{COMP_WORDS[@]:1:COMP_CWORD-1}}")
    local last=$((${{#context[@]}} - 1))
    # Readline replaces only the value when '=' is a word break.
    if [[ ${{context[last]}} == = ]]; then
        unset "context[$last]"
    elif [[ $cur == = ]]; then
        cur=""
    elif [[ $cur == --*=* && $cur != "$2" ]]; then
        context+=("${{cur%%=*}}")
        cur="$2"
    fi
    local deeper
    deeper=$(roller _complete -- "${{context[@]}}" "$cur")
    COMPREPLY=( $(compgen -W "${{deeper}}" -- "${{cur}}") )
}}
complete -o default -F _roller_completion roller
"""
    if shell == "zsh":
        return f"""#compdef roller
# After compinit, load with: eval "$(roller completion zsh)"
_roller_completion() {{
    local -a candidates
    local -a subs=({subcommands_text})
    local -a top_opts=(--version -h --help)
    if (( CURRENT <= 2 )); then
        candidates=( ${{subs}} ${{top_opts}} )
    else
        candidates=( ${{(f)"$(roller _complete -- "${{(@)words[2,CURRENT-1]}}" "${{words[CURRENT]}}")"}} )
    fi
    if ! compadd -- "${{candidates[@]}}"; then
        compset -P 1 '--*='
        _files
    fi
}}
compdef _roller_completion roller
"""
    return f"""# Load with: roller completion fish | source
function _roller_completion
    set -l context (commandline -opc)
    set -l current (commandline -ct)
    set -l suggestions (roller _complete -- $context[2..-1] "$current")
    if set -q suggestions[1]
        printf '%s\\n' $suggestions
    else
        __fish_complete_path "$current"
    end
end
complete -c roller -f -n '__fish_use_subcommand' -a '{subcommands_text}'
complete -c roller -n '__fish_use_subcommand' -s h -l help -d 'show help'
complete -c roller -n '__fish_use_subcommand' -l version -d 'show the Roller version'
complete -c roller -f -n 'not __fish_use_subcommand' -a '(_roller_completion)'
"""


def _completion_script(args: argparse.Namespace) -> int:
    print(script(args.shell))
    return 0


def _complete(words: Sequence[str]) -> int:
    current = words[-1] if words else ""
    for candidate in candidates(words[:-1], current):
        print(candidate)
    return 0
