# agent-ops-mini

[![CI](https://github.com/Xylos-Labs/agent-ops-mini/actions/workflows/ci.yml/badge.svg)](https://github.com/Xylos-Labs/agent-ops-mini/actions/workflows/ci.yml)
[![GitHub stars](https://img.shields.io/github/stars/Xylos-Labs/agent-ops-mini?style=flat)](https://github.com/Xylos-Labs/agent-ops-mini/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/Xylos-Labs/agent-ops-mini?style=flat)](https://github.com/Xylos-Labs/agent-ops-mini/network/members)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

Tiny observability toolkit for coding agents: LLM cost tracking, prompt versioning, and tool-call tracing. No server, no API key, no GPU, no dependencies.

Built by [Xylos Labs](https://github.com/Xylos-Labs) as an open-source, reproducible project. The store is one JSONL file, one record per line, so you can read it, grep it, and back it up like any other file.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# Track what a model call cost
python -m agent_ops cost log --model gpt-4o-mini --input-tokens 1200 --output-tokens 300
python -m agent_ops cost summary --days 7
# Warn and exit with status 1 if the last 7 days cost more than 5 USD
python -m agent_ops cost summary --days 7 --budget 5

# Version a prompt, then change it and compare
python -m agent_ops prompts save --name greeting --text "Hello, how can I help?"
python -m agent_ops prompts save --name greeting --text "Hello! How can I help today?"
python -m agent_ops prompts diff --name greeting --from 1 --to 2
python -m agent_ops prompts rollback --name greeting --version 1

# Trace tool calls and find the slow ones
python -m agent_ops traces log --tool search --duration-ms 350 --status ok
python -m agent_ops traces log --tool build --duration-ms 4200 --status error
python -m agent_ops traces list --slow 1000
python -m agent_ops traces list --status error
python -m agent_ops traces summary
python -m agent_ops traces export --out traces.csv

# Check the store for unreadable or broken records
python -m agent_ops doctor
```

## Shell completion

After installing the CLI, generate a script for your shell. The script uses
the installed parser's commands and flags. Regenerate it after upgrades.

**Bash** — save the script and load it in your current shell.

```bash
mkdir -p ~/.bash_completion.d
agent-ops completion bash > ~/.bash_completion.d/agent-ops
source ~/.bash_completion.d/agent-ops
```

Add the `source` line to `~/.bashrc` to load it in new shells.

**Zsh** — save the autoload function.

```zsh
mkdir -p ~/.zsh/completions
agent-ops completion zsh > ~/.zsh/completions/_agent-ops
```

In `~/.zshrc`, put `fpath=(~/.zsh/completions $fpath)` before completion
initialization. If your setup doesn't already initialize completion, follow
it with `autoload -Uz compinit && compinit`. Start a new shell.

Try typing `agent-ops traces log --du` and pressing Tab to complete
`--duration-ms`. The scripts suggest names, without reading your store.

## How it works

**Store.** Run `agent-ops init` to create an empty store without replacing existing records. Default `~/.agent-ops/ops.jsonl`. Override with `--store PATH` or `AGENT_OPS_STORE`. Each record has `id`, `timestamp`, `kind` (`cost`, `prompt` or `trace`), plus the fields for that kind. Writes take an exclusive lock on a sidecar `ops.jsonl.lock` file, so several agents can log at once without losing or mixing lines; reads never wait on it.

**Cost.** Cost is computed from a small built-in per-1M-token price table for common models (gpt-4o, gpt-4o-mini, claude-sonnet-4, claude-haiku, gemini-2.5-flash). Prices are a snapshot of public list prices and are approximate. An unknown model costs 0.00 and is flagged `price_unknown: true`; pass `--price-in` / `--price-out` (USD per 1M tokens) to override for one call.

**Prompts.** Versions auto-increment per name. `show` prints the latest version by default; `diff` is a plain unified diff; `rollback` saves a new version whose text copies the old one, so history is never rewritten.

**Traces.** `list` shows newest first; `--slow MS` keeps only calls slower than MS. `summary` reports per-tool call counts, average and max duration, and error counts, and names the slowest tool (highest average duration). `export --out PATH` writes trace records to CSV (`timestamp,session,tool,duration_ms,status`) with optional `--tool`, `--status`, and `--slow` filters.

**Doctor.** `doctor` prints the store path, the record count and one line per problem (line number and reason): lines that are not JSON, missing fields, unknown kinds, and timestamps that are invalid or have no timezone. It exits 0 when the store is healthy (a missing store counts as healthy and empty) and 1 when it finds problems, so it can run in CI or a cron job.

## Project layout

```
src/agent_ops/   package: store (JSONL), cost (prices), prompts (versions), traces, CLI
tests/           pytest: cost, prompts, traces, CLI subprocess
```

## Contributors

Thanks to everyone who has contributed!

[![Contributors](https://contrib.rocks/image?repo=Xylos-Labs/agent-ops-mini)](https://github.com/Xylos-Labs/agent-ops-mini/graphs/contributors)

Want to help? See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Code: MIT (see [LICENSE](LICENSE)).
