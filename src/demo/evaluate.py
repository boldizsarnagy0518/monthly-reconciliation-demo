"""Scores a finished result against the planted error list. Runs only after matching is done."""

import csv
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from reconcile.match import Issue

from .generate import PLANTED_FILE


@dataclass(frozen=True)
class Score:
    planted: Counter  # per error type
    found: Counter
    missed: list[dict]
    false_alarms: list[Issue]


def score(issues: list[Issue], planted_folder: Path) -> Score:
    """An error counts as found only if type, status, orders, amount and document all agree."""
    with open(planted_folder / PLANTED_FILE, encoding="utf-8", newline="") as f:
        planted = list(csv.DictReader(f))
    unexplained = list(issues)
    found, missed = Counter(), []
    for error in planted:
        hit = next((i for i in unexplained if _same(i, error)), None)
        if hit:
            unexplained.remove(hit)  # one issue can answer for one planted error only
            found[error["type"]] += 1
        else:
            missed.append(error)
    return Score(Counter(e["type"] for e in planted), found, missed, unexplained)


def _same(issue: Issue, error: dict) -> bool:
    return (
        issue.type == error["type"]
        and issue.status == error["expected_status"]
        and set(issue.orders) == set(error["orders"].split())
        and issue.amount == Decimal(error["amount"])
        and (not error["document"] or error["document"] in issue.documents)
    )
