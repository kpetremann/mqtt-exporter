# Developer guide

## Issues first

Open a GitHub issue before you open a pull request, then link the issue in the pull request.

Bug fixes must address a problem you hit while running mqtt-exporter. Fixes found only by reading or analyzing the code will be closed. Describe how you hit the problem in the issue.

## AI usage

Any AI usage must be disclosed in the Pull Request, including:
- Usage (e.g. minor suggestions, partial code, majority of implementation): 
- Estimated percentage of AI-generated content (e.g. everything, major part, minor part, none)

The contributor:
- Must ensure the quality of provided of the code is good, and must have been tested prior being pushed.
- Must be able to understand the code changes. **Purely vibe coded contribution without real developer experience is forbidden.**

This helps maintain transparency and review quality.

## Requirements

Please add/adapt **unit tests** for new features or bug fixes.

Before pushing a commit, run the checks described in [Run the checks](#run-the-checks).

## Coding style

Follow usual best practices:
  * document your code (inline and docstrings)
  * constants are in upper case
  * use comprehensible variable name
  * one function = one purpose
  * function name should perfectly define its purpose

## Dev environment

The project uses [uv](https://docs.astral.sh/uv/) to manage Python, dependencies and builds. Dependencies are declared in `pyproject.toml` and pinned in `uv.lock`.

### Set up the environment

To create `.venv/` with the app and all dev tools, run:

```sh
uv sync
```

To install the Git hooks that run the checks on each commit, run:

```sh
uv run pre-commit install
```

### Run the checks

| Check | Command |
| --- | --- |
| Format code and sort imports | `uv run ruff format && uv run ruff check --select I --fix` |
| Lint | `uv run ruff check` |
| Type check | `uv run ty check` |
| Tests | `uv run pytest` |

### Run the exporter

```sh
uv run mqtt-exporter
```

To parse one message and print the resulting metrics, without connecting to a broker:

```sh
uv run mqtt-exporter --test
```

### Change dependencies

To add a runtime dependency, run `uv add <package>`. For a dev tool, run `uv add --dev <package>`. Both commands update `pyproject.toml` and `uv.lock`; commit both files.
