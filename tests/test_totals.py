"""Do the totals add up? The files are summed here again, without using the loader."""

import csv
from dataclasses import replace
from decimal import Decimal

import openpyxl
import polars as pl

from reconcile.cli import unexplained


def _hungarian(text: str) -> Decimal:
    return Decimal(text.replace(" ", "").replace(",", "."))


def test_loaded_totals_equal_the_raw_files(month):
    config, totals = month.config, month.result.totals
    with open(config.orders.path, encoding="cp1250", newline="") as f:
        orders = sum(_hungarian(r["Bruttó végösszeg"]) for r in csv.DictReader(f, delimiter=";"))
    with open(config.payouts.path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    gross, fees, net = (sum(Decimal(r[c].replace(",", "")) for r in rows) for c in ("gross_amount", "fee", "net_amount"))
    cells = [r[4] for r in openpyxl.load_workbook(config.invoices.path)["Számlák"].iter_rows(min_row=2, values_only=True)]
    invoices = sum(_hungarian(c) if isinstance(c, str) else Decimal(str(c)) for c in cells)

    assert (totals["orders"], totals["payouts"], totals["invoices"]) == (orders, gross, invoices)
    assert (totals["fees"], totals["net"]) == (fees, net)
    assert gross - fees == net


def test_every_forint_is_explained(month):
    """Order total + effect of every issue = file total, exactly, for payouts and for invoices."""
    assert unexplained(month.result) == (Decimal(0), Decimal(0))


def test_the_total_check_notices_a_lost_issue(month):
    lossy = replace(month.result, issues=[i for i in month.result.issues if i.type != "missing_payment"])
    assert unexplained(lossy)[0] != 0


def test_every_order_has_exactly_one_status(month):
    orders = month.result.orders
    assert orders.height == orders["number"].n_unique() == 1500
    by_status = orders.group_by("status").agg(pl.len(), pl.col("amount").sum())
    assert by_status["len"].sum() == 1500
    assert by_status["amount"].sum() == month.result.totals["orders"]


def test_money_is_never_a_float(month):
    totals, issues = month.result.totals, month.result.issues
    assert all(isinstance(v, Decimal) for v in totals.values())
    assert all(isinstance(v, Decimal) for i in issues for v in (i.amount, i.payout_diff, i.invoice_diff))
    assert month.result.orders.schema["amount"] == pl.Decimal(18, 2)
