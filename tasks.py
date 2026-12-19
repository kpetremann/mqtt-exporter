"""Some tasks."""

import os

from invoke.context import Context
from invoke.tasks import task

PATH = os.path.dirname(os.path.realpath(__file__))


@task
def install(cmd: Context) -> None:
    """Install virtualenv."""
    cmd.run(f"python -m venv {PATH}/.venv")
    with cmd.prefix(f"source {PATH}/.venv/bin/activate"):
        cmd.run(f"pip install -r {PATH}/requirements/dev.txt")


@task
def reformat(cmd: Context) -> None:
    """Sort imports and format code using ruff."""
    with cmd.prefix(f"source {PATH}/.venv/bin/activate"):
        cmd.run(f"ruff check --select I --fix {PATH}")
        cmd.run(f"ruff format {PATH}")


@task
def start(cmd: Context) -> None:
    """Start the app."""
    with cmd.prefix(f"source {PATH}/.venv/bin/activate"):
        cmd.run(f"python {PATH}/exporter.py")


@task
def test(cmd: Context) -> None:
    """Run tests."""
    with cmd.prefix(f"source {PATH}/.venv/bin/activate"):
        cmd.run(f"pytest {PATH}/tests/")
        cmd.run(f"ruff check {PATH}")
        cmd.run(f"ruff format --check {PATH}")
