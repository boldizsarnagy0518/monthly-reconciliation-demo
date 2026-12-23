"""The whole demo in one command: create the exports, compare them, then score the result."""

import sys
from pathlib import Path

from reconcile.cli import run
from reconcile.config import SetupError, load_config

from .evaluate import score
from .generate import build, write_answers, write_inputs


def main() -> None:
    try:
        config = load_config(Path("config.toml"))
        data = build()
        write_inputs(data, config.orders.path.parent)
        answers = config.orders.path.parent.parent / "planted"
        write_answers(data, answers)
        result = run(config)
    except SetupError as error:
        sys.exit(f"Error: {error}")
    # Only now, with the report finished, is the planted error list opened.
    outcome = score(result.issues, answers)
    print(f"Planted errors: {outcome.found.total()} of {outcome.planted.total()} found, "
          f"{len(outcome.false_alarms)} false alarms")


if __name__ == "__main__":
    main()
