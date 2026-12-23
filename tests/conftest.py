import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from demo.generate import DemoData, build, write_answers, write_inputs
from reconcile.cli import compare, run
from reconcile.config import Config, load_config
from reconcile.match import Result

PROJECT = Path(__file__).resolve().parent.parent


@dataclass
class Month:
    data: DemoData
    config: Config
    result: Result
    answers: Path  # kept in a separate folder, written only after matching has finished


def run_month(folder: Path, seed: int, report: bool = True) -> Month:
    work, answers = folder / "work", folder / "answers"
    work.mkdir()
    shutil.copy(PROJECT / "config.toml", work)
    config = load_config(work / "config.toml")
    data = build(seed)
    write_inputs(data, config.orders.path.parent)
    result = run(config) if report else compare(config)[1]  # at this point no planted error list exists on disk for this month
    write_answers(data, answers)
    return Month(data, config, result, answers)


@pytest.fixture(scope="session")
def month(tmp_path_factory) -> Month:
    """The same month that `uv run demo` creates."""
    return run_month(tmp_path_factory.mktemp("month"), seed=2026)
