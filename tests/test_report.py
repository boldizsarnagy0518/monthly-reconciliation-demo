"""The Excel file itself: sorting, links back to the source, and formulas."""

import csv

import openpyxl
import pytest

from reconcile.report import COPIES, ISSUES, ORDERS, SUMMARY
from reconcile.texts import _TEXTS, STATUS, TYPES


@pytest.fixture(scope="module")
def book(month):
    return openpyxl.load_workbook(month.config.report_path, data_only=True)


def test_issue_list_is_complete_and_sorted_by_amount(month, book):
    rows = list(book[ISSUES].iter_rows(min_row=2, values_only=True))
    assert len(rows) == len(month.result.issues) == 99
    amounts = [r[3] for r in rows]
    assert amounts == sorted(amounts, reverse=True)
    assert all(r[6] and r[7] for r in rows)  # every issue has a reason and a next step


def test_every_link_lands_on_the_right_source_row(month, book):
    """Follow each link, and compare the row it lands on with the document the issue is about."""
    links = {cell.coordinate: cell.hyperlink.location for row in book[ISSUES].iter_rows(min_row=2, min_col=11)
             for cell in row if cell.hyperlink}
    assert len(links) == sum(len(i.sources) for i in month.result.issues)
    for position, issue in enumerate(month.result.issues, 2):
        landed = []
        for cell in book[ISSUES][position][10:]:
            if cell.hyperlink:
                sheet, target = cell.hyperlink.location.rsplit("!", 1)
                landed.append(book[sheet.strip("'")][target].value)
        assert landed == [*issue.orders, *issue.documents]


def test_source_copies_have_the_same_rows_as_the_files(month, book):
    with open(month.config.payouts.path, encoding="utf-8", newline="") as f:
        original = list(csv.reader(f))
    copy = [[c or "" for c in row[: len(original[0])]] for row in book[COPIES["payouts"]].iter_rows(values_only=True)]
    assert copy == original


def test_stored_formula_results_match_the_data(month, book):
    """Previews show the stored results, so they must be right even before Excel recalculates."""
    summary = book[SUMMARY]
    cards = [summary.cell(6, column).value for column in (2, 4, 6)]
    statuses = [r[7] for r in book[ORDERS].iter_rows(min_row=2, values_only=True)]
    assert cards == [statuses.count(STATUS[s]) for s in ("ok", "problem", "check")]
    label = next(c for row in summary.iter_rows() for c in row if c.value == "Megmagyarázatlan különbség")
    assert [summary.cell(label.row, column).value for column in (6, 7)] == [0, 0]


def test_every_issue_type_has_texts():
    assert {type_ for type_, _ in _TEXTS} == set(TYPES)
