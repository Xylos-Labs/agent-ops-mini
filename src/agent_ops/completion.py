"""Generate static shell completions from the CLI parser, without reading the store."""

import argparse
from shlex import quote
from textwrap import indent


def _commands(parser, path="agent-ops"):
    # argparse exposes no public iterator over the registered subparsers.
    names, children, values = [], {}, []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            children.update(action.choices)
            names.extend(action.choices)
        elif action.option_strings:
            names.extend(action.option_strings)
            if action.nargs != 0:
                values.extend(action.option_strings)
        elif action.choices:
            names.extend(action.choices)
    yield path, names, values
    for name, child in children.items():
        yield from _commands(child, f"{path} {name}")


def completion_script(parser, shell):
    """Walk completed words and offer just the current command's options."""
    bash = shell == "bash"
    words = '"${COMP_WORDS[@]:1:COMP_CWORD-1}"' if bash else '"${words[@]:1:$((CURRENT-2))}"'
    steps, suggestions = [], []
    for path, names, values in _commands(parser):
        if path != "agent-ops":
            steps.append(f"    {quote(path)}) cmd_path={quote(path)} ;;")
        if values:
            patterns = "|".join(quote(f"{path} {flag}") for flag in values)
            steps.append(f"    {patterns}) skip=1 ;;")
        if bash:
            complete = f'COMPREPLY=( $(compgen -W {quote(" ".join(names))} -- "$cur") )'
        else:
            complete = "compadd -- " + " ".join(map(quote, names))
        suggestions.append(f"  {quote(path)}) {complete} ;;")

    transitions = "\n".join(steps)
    candidates = "\n".join(suggestions)
    body = f"""local cmd_path=agent-ops word skip=0
for word in {words}; do
  if (( skip )); then
    skip=0
    continue
  fi
  case "$cmd_path $word" in
{transitions}
  esac
done
if (( skip )); then return 0; fi
case "$cmd_path" in
{candidates}
esac"""
    if bash:
        return (
            '_agent_ops() {\n  local cur="${COMP_WORDS[COMP_CWORD]}"\n'
            "  COMPREPLY=()\n" + indent(body, "  ") +
            "\n}\ncomplete -F _agent_ops agent-ops"
        )
    return "#compdef agent-ops\n" + body
