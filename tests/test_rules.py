"""Each matching rule on a handful of rows, including cases that the demo month does not contain."""

import datetime as dt
from decimal import Decimal

import polars as pl
import pytest

from reconcile.config import Rules, Source
from reconcile.load import MONEY, Table
from reconcile.match import name_key, one_typo_apart, reconcile
from reconcile.texts import explain

RULES = Rules("HUF", "WS", 5, "card", Decimal("1.4"), Decimal("1.00"), 5, 8)


def _table(kind: str, rows: list[tuple]) -> Table:
    names = {"orders": ["number", "day", "customer", "amount"], "invoices": ["number", "day", "customer", "reference", "amount"],
             "payouts": ["number", "day", "customer", "reference", "amount", "fee", "channel"]}[kind]
    records = []
    for i, values in enumerate(rows, 2):
        r = dict(zip(names, values, strict=False))
        r = {"row": i, "date": dt.date(2026, 11, 1) + dt.timedelta(days=r.pop("day") - 1)} | r
        r["amount"] = Decimal(r["amount"])
        if kind == "payouts":
            r["fee"] = Decimal(r.get("fee", 0))
            r["net"], r["channel"] = r["amount"] - r["fee"], r.get("channel", "bank")
        records.append(r)
    text = {"row": pl.Int64, "date": pl.Date, "number": pl.String, "customer": pl.String, "amount": MONEY}
    extra = {"invoices": {"reference": pl.String},
             "payouts": {"reference": pl.String, "fee": MONEY, "net": MONEY, "channel": pl.String}}.get(kind, {})
    empty = pl.DataFrame(schema={"row": pl.Int64, "column": pl.String, "value": pl.String})
    return Table(Source(kind, None, {}, ",", []), [], [], pl.DataFrame(records, schema=text | extra), empty)


def _found(orders, payouts, invoices=None):
    """Runs the rules. Without `invoices`, every order gets a correct one."""
    if invoices is None:
        invoices = [(f"SZ{i}", o[1], o[2], o[0], o[3]) for i, o in enumerate(orders)]
    # A last, unrelated order in December keeps the payout file "open" long enough for due dates.
    orders = [*orders, ("WS-99999", 40, "Utolsó Vevő", 777)]
    payouts = [*payouts, ("TXLAST", 40, "Utolsó Vevő", "WS-99999", 777)]
    invoices = [*invoices, ("SZLAST", 40, "Utolsó Vevő", "WS-99999", 777)]
    result = reconcile(_table("orders", orders), _table("payouts", payouts), _table("invoices", invoices), RULES)
    for issue in result.issues:
        assert "{" not in "".join(explain(issue))  # every issue has a complete explanation
    effect = [sum(getattr(i, side) for i in result.issues) for side in ("payout_diff", "invoice_diff")]
    base = result.totals["orders"] - result.totals["documented_refunds"]
    assert [base + e for e in effect] == [result.totals["payouts"], result.totals["invoices"]]
    return [(i.type, i.status, i.reason, i.orders, int(i.amount)) for i in result.issues]


A = ("WS-10010", 1, "Kovács Anna", 5000)
B = ("WS-10020", 2, "Kovács Anna", 7000)
C = ("WS-10030", 3, "Szabó Ödön", 9000)


def test_clean_month_has_no_issues():
    assert _found([A, C], [("T1", 2, "KOVACS ANNA", "ws 10010 köszönöm", 5000), ("T2", 4, "", "WS10030", 9000, "126", "card")]) == []


def test_wrong_amount_is_certain_when_nothing_else_fits():
    assert _found([A], [("T1", 2, "Kovács Anna", "WS-10010", 4500)]) == [("wrong_payment", "problem", "less", ("WS-10010",), 500)]


def test_typo_that_hits_another_existing_order_is_not_booked_there():
    """The payer typed 10030 instead of 10020. Order 10030 is paid by its own customer."""
    payouts = [("T1", 4, "Szabó Ödön", "WS-10030", 9000), ("T2", 4, "Kovács Anna", "WS-10030", 7000)]
    assert _found([B, C], payouts) == [("mistyped_reference", "check", "mistyped", ("WS-10020",), 7000)]


def test_typo_that_hits_an_unpaid_order_of_the_same_amount_is_not_accepted_silently():
    """Number and amount fit order 10030, but the payer is the customer of unpaid order 10020."""
    same_price = ("WS-10030", 3, "Szabó Ödön", 7000)
    assert _found([B, same_price], [("T1", 4, "Kovács Anna", "WS-10030", 7000)]) == [
        ("ambiguous", "check", "several_orders", ("WS-10030", "WS-10020"), 7000)]
    # Without such a rival, a payment by someone else is fine.
    assert _found([same_price], [("T1", 4, "Kovács Anna", "WS-10030", 7000)]) == []


def test_same_amount_alone_is_not_enough_for_a_suggestion():
    found = _found([A], [("T1", 2, "Idegen Név", "köszönöm", 5000)])
    assert found == [("missing_payment", "problem", "missing", ("WS-10010",), 5000), ("unknown_order", "check", "no_order_found", (), 5000)]


def test_two_equally_good_orders_are_both_offered():
    twin = ("WS-10055", 1, "Kovács Anna", 5000)
    assert _found([A, twin], [("T1", 2, "Kovács Anna", "köszönöm", 5000)]) == [
        ("ambiguous", "check", "several_orders", ("WS-10010", "WS-10055"), 5000)]


def test_combined_payment_with_all_numbers_is_settled_but_a_partial_list_is_not():
    assert _found([A, B], [("T1", 3, "Kovács Anna", "WS-10010, WS-10020", 12000)]) == []
    assert _found([A, B], [("T1", 3, "Kovács Anna", "WS-10010", 12000)]) == [
        ("combined_payment", "check", "sum_fits", ("WS-10010", "WS-10020"), 12000)]


def test_combined_payment_with_a_different_sum_goes_to_a_person():
    assert _found([A, B], [("T1", 3, "Kovács Anna", "WS-10010 WS-10020", 11000)]) == [
        ("combined_payment", "check", "list_differs", ("WS-10010", "WS-10020"), 11000)]
    paid_already = [("T0", 2, "Kovács Anna", "WS-10010", 5000), ("T1", 3, "Kovács Anna", "WS-10010 WS-10020", 12000)]
    assert _found([A, B], paid_already) == [("combined_payment", "check", "list_overlaps", ("WS-10010", "WS-10020"), 12000)]


def test_several_possible_sums_are_not_decided():
    orders = [(f"WS-1000{i}", 1, "Kovács Anna", amount) for i, amount in enumerate([1000, 4000, 2000, 3000])]
    found = _found(orders, [("T1", 2, "Kovács Anna", "rendelés", 5000)])
    assert found[0][:3] == ("ambiguous", "check", "several_sums")


def test_part_payments_survive_a_stray_payment_on_the_same_order():
    payouts = [("T1", 4, "Szabó Ödön", "WS-10030", 4000), ("T2", 5, "Szabó Ödön", "WS-10030", 5000),
               ("T3", 4, "Kovács Anna", "WS-10030", 7000)]
    assert _found([B, C], payouts) == [("mistyped_reference", "check", "mistyped", ("WS-10020",), 7000)]


@pytest.mark.parametrize(("second", "status", "reason"), [(5000, "problem", "same_amount"), (1200, "check", "other_amount")])
def test_second_document_for_a_settled_order(second, status, reason):
    pay = ("T1", 2, "Kovács Anna", "WS-10010", 5000)
    assert _found([A], [pay, ("T2", 3, "Kovács Anna", "WS-10010", second)]) == [
        ("double_payment", status, reason, ("WS-10010",), second)]
    bills = [("S1", 1, "Kovács Anna", "WS-10010", 5000), ("S2", 2, "Kovács Anna", "WS-10010", second)]
    assert _found([A], [pay], bills) == [("duplicate_invoice", status, reason, ("WS-10010",), second)]


@pytest.mark.parametrize(
    ("refund", "credit", "expected"),
    [(1500, 1500, None), (1500, 0, ("no_credit_note", 1500)), (0, 1500, ("no_refund", 1500)), (1500, 1000, ("amounts_differ", 500))],
)
def test_refunds_need_a_matching_credit_note(refund, credit, expected):
    payouts = [("T1", 2, "Kovács Anna", "WS-10010", 5000)] + ([("T2", 9, "Kovács Anna", "WS-10010", -refund)] if refund else [])
    bills = [("S1", 1, "Kovács Anna", "WS-10010", 5000)] + ([("S2", 9, "Kovács Anna", "WS-10010", -credit)] if credit else [])
    want = [("refund_mismatch", "problem", expected[0], ("WS-10010",), expected[1])] if expected else []
    assert _found([A], payouts, bills) == want


@pytest.mark.parametrize(("channel", "day", "late"), [("bank", 9, False), ("bank", 10, True), ("card", 6, False), ("card", 7, True)])
def test_late_means_after_the_last_allowed_day(channel, day, late):
    fee = "70" if channel == "card" else "0"
    assert bool(_found([A], [("T1", day, "Kovács Anna", "WS-10010", 5000, fee, channel)])) is late


@pytest.mark.parametrize(("fee", "wrong"), [("70.00", False), ("71.00", False), ("71.01", True), ("68.99", True)])
def test_fee_tolerance_is_exact(fee, wrong):
    assert bool(_found([A], [("T1", 2, "", "WS-10010", 5000, fee, "card")])) is wrong


def test_missing_payment_near_the_end_of_the_file_may_still_arrive():
    late_order = ("WS-10077", 38, "Kovács Anna", 5000)
    assert _found([late_order], []) == [("missing_payment", "check", "not_due", ("WS-10077",), 5000)]


def test_no_payments_at_all():
    empty = _table("payouts", [])
    result = reconcile(_table("orders", [A]), empty, _table("invoices", [("S1", 1, "Kovács Anna", "WS-10010", 5000)]), RULES)
    assert [(i.type, i.status) for i in result.issues] == [("missing_payment", "problem")]


def test_names_and_typing_errors():
    assert name_key("KOVACS ANNA") == name_key("Kovács Anna") == name_key(" Anna  Kovács")
    assert name_key("Őri Tünde") == name_key("ORI TUNDE")
    assert all(one_typo_apart("10234", x) for x in ("10243", "10239", "1034", "102234"))
    assert not any(one_typo_apart("10234", x) for x in ("10234", "10342", "12034"[::-1], "102"))
