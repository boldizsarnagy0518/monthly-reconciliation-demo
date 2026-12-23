"""Is every planted error found, and does the tool stay quiet otherwise?"""

import ast
import subprocess
import sys

import pytest
from conftest import PROJECT, run_month

from demo.evaluate import score
from reconcile.cli import unexplained
from reconcile.match import OK


def test_every_planted_error_is_found(month):
    outcome = score(month.result.issues, month.answers)
    assert outcome.planted.total() == 99
    assert outcome.missed == []
    assert outcome.found == outcome.planted


def test_no_false_alarms(month):
    assert score(month.result.issues, month.answers).false_alarms == []


def test_harmless_lookalikes_are_matched(month):
    status = dict(month.result.orders.select("number", "status").iter_rows())
    assert len(month.data.harmless) == 37
    wrong = [(h["type"], o.number) for h in month.data.harmless for o in h["orders"] if status[o.number] != OK]
    assert wrong == []


@pytest.mark.parametrize("seed", [9001, 9002, 9003, 9004, 9005, 9006])
def test_other_random_months(tmp_path, seed):
    other = run_month(tmp_path, seed, report=False)
    outcome = score(other.result.issues, other.answers)
    assert (outcome.missed, outcome.false_alarms) == ([], [])
    assert unexplained(other.result) == (0, 0)


def test_scoring_notices_a_missed_error_and_a_false_alarm(month):
    """The scoring itself must be able to fail."""
    first, *rest = month.result.issues
    assert len(score(rest, month.answers).missed) == 1
    assert len(score([first, first, *rest], month.answers).false_alarms) == 1


def test_matching_code_does_not_import_the_demo_package():
    for file in (PROJECT / "src/reconcile").glob("*.py"):
        text = file.read_text(encoding="utf-8")
        assert "planted" not in text, file.name
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import | ast.ImportFrom):
                names = [getattr(node, "module", None) or "", *(a.name for a in node.names)]
                assert not any(n.split(".")[0] == "demo" for n in names), file.name


def test_matching_never_opens_the_planted_list(month):
    """Runs the real command with the list right next to the inputs and logs every file it opens."""
    work = month.config.orders.path.parents[2]
    planted = work / "data" / "planted"
    planted.mkdir(exist_ok=True)
    (planted / "planted_errors.csv").write_bytes((month.answers / "planted_errors.csv").read_bytes())
    script = (
        "import sys; opened = []\n"
        "sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == 'open' else None)\n"
        "from pathlib import Path; from reconcile.cli import run; from reconcile.config import load_config\n"
        "run(load_config(Path('config.toml')))\n"
        "print('INPUTS', sum('rendelesek_' in p for p in opened)); print('PLANTED', sum('planted' in p for p in opened))"
    )
    done = subprocess.run([sys.executable, "-c", script], cwd=work, capture_output=True, text=True, check=True)
    assert "INPUTS 0" not in done.stdout  # the log does see the files that are opened
    assert "PLANTED 0" in done.stdout
