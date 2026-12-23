"""The matching rules.

Payments and invoices are compared to orders with the same three rules, in this order:

1. The order number in the reference is right and the amounts agree: settled.
2. One document lists several order numbers and equals their sum: settled.
3. Everything left over is searched for an order that is still open. Whatever this finds is only a
   suggestion: it goes to "please check" with the evidence, and is never booked as a match.

What rule 3 cannot explain is reported as a definite difference (missing, wrong amount, duplicate).
Texts for people live in texts.py; this file only produces codes and facts.
"""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations

import polars as pl

from .config import Rules
from .load import Table

OK, PROBLEM, CHECK = "ok", "problem", "check"
ZERO = Decimal(0)
CENT = Decimal("0.01")
SEARCH_DAYS = 60  # a left-over document is only compared to orders at most this much older
MAX_COMBINED_ORDERS = 4


@dataclass(frozen=True)
class Order:
    row: int
    number: str
    date: date
    customer: str
    amount: Decimal
    name_key: str


@dataclass(frozen=True)
class Doc:
    """One payment row or one invoice."""

    kind: str  # "payouts" or "invoices"
    row: int
    number: str
    date: date
    customer: str
    amount: Decimal
    name_key: str
    reference: str
    found: tuple[str, ...]  # well-formed order numbers in the reference
    refs: tuple[str, ...]  # those of them that exist in the orders export
    digits: tuple[str, ...]  # every number in the reference that could be a mistyped order number
    channel: str = ""
    fee: Decimal = ZERO
    net: Decimal = ZERO


@dataclass(frozen=True)
class Issue:
    type: str
    status: str  # PROBLEM = certain, CHECK = a person must decide
    reason: str  # key of the explanation in texts.py
    amount: Decimal  # the money concerned, always positive; the report is sorted by this
    orders: tuple[str, ...] = ()
    documents: tuple[str, ...] = ()
    sources: tuple[tuple[str, int], ...] = ()  # (kind, row in the source file)
    payout_diff: Decimal = ZERO  # how far this issue moves the payout total away from the order total
    invoice_diff: Decimal = ZERO  # the same for the invoice total
    facts: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Result:
    issues: list[Issue]
    orders: pl.DataFrame  # one line per order with its status
    totals: dict[str, Decimal]


def reconcile(orders: Table, payouts: Table, invoices: Table, rules: Rules) -> Result:
    book = {
        r["number"]: Order(r["row"], r["number"], r["date"], r["customer"], r["amount"], name_key(r["customer"]))
        for r in orders.rows.iter_rows(named=True)
    }
    payout_docs = _docs(payouts, book, rules)
    invoice_docs = _docs(invoices, book, rules)
    payments = [d for d in payout_docs if d.amount >= 0]
    refunds = [d for d in payout_docs if d.amount < 0]
    bills = [d for d in invoice_docs if d.amount >= 0]
    credit_notes = [d for d in invoice_docs if d.amount < 0]

    last_payout = max((d.date for d in payout_docs), default=None)
    paid, issues = _allocate("payments", book, payments, rules, last_payout)
    billed, invoice_issues = _allocate("invoices", book, bills, rules)
    refund_issues, documented_refunds = _compare_refunds(book, refunds, credit_notes)
    issues += invoice_issues + refund_issues
    issues += _late_payouts(book, paid, rules)
    issues += _fee_differences(book, payout_docs, rules)
    for table in (orders, payouts, invoices):
        issues += _unreadable_rows(table)
    issues.sort(key=lambda i: (-i.amount, i.type, i.orders, i.sources))

    totals = {
        "orders": sum((o.amount for o in book.values()), ZERO),
        "payouts": sum((d.amount for d in payout_docs), ZERO),
        "invoices": sum((d.amount for d in invoice_docs), ZERO),
        "documented_refunds": documented_refunds,
        "fees": sum((d.fee for d in payout_docs), ZERO),
        "net": sum((d.net for d in payout_docs), ZERO),
    }
    return Result(issues, _order_table(book, paid, billed, refunds, credit_notes, issues), totals)


# --- rules 1 to 3, shared by payments and invoices ------------------------------------------------


def _allocate(
    kind: str, book: dict[str, Order], docs: list[Doc], rules: Rules, last_payout: date | None = None
) -> tuple[dict[str, list[Doc]], list[Issue]]:
    """Returns the settled documents per order, and an issue for everything else."""
    settled: dict[str, list[Doc]] = {}
    left_over: list[Doc] = []
    issues: list[Issue] = []

    by_order: dict[str, list[Doc]] = defaultdict(list)
    lists_several = []
    for doc in docs:
        if len(doc.refs) == 1:
            by_order[doc.refs[0]].append(doc)
        elif doc.refs:
            lists_several.append(doc)
        else:
            left_over.append(doc)

    # Rule 1: right order number, right amount. Part payments count when they add up exactly.
    for number, group in by_order.items():
        order = book[number]
        exact = [d for d in group if d.amount == order.amount]
        if sum(d.amount for d in group) == order.amount:
            settled[number] = group
        elif exact:
            best = min(exact, key=lambda d: (d.name_key != order.name_key, d.date, d.row))
            settled[number] = [best]
            left_over += [d for d in group if d is not best]
        else:
            left_over += group

    # Rule 2: one document names every order it covers, and the sum is exact.
    claimed: set[str] = set()  # open orders that already appear in an issue

    def claim(numbers: tuple[str, ...]) -> Decimal:
        """Order value that this issue explains. Each open order is counted once."""
        new = [n for n in numbers if n not in settled and n not in claimed]
        claimed.update(new)
        return sum((book[n].amount for n in new), ZERO)

    for doc in lists_several:
        total = sum(book[n].amount for n in doc.refs)
        if total == doc.amount and not any(n in settled for n in doc.refs):
            settled |= {n: [doc] for n in doc.refs}
        else:
            facts = {"kind": kind, "expected": total, "got": doc.amount}
            reason = "list_differs" if total != doc.amount else "list_overlaps"
            issues.append(_issue(book, "combined_payment", CHECK, reason, [doc], doc.refs,
                                 doc.amount - claim(doc.refs), facts=facts))

    # Rule 1 is not blind: the number and the amount fit this order, but the name, the amount and a
    # one-digit typo fit another open order just as well. That is a question, not a match.
    open_orders = [o for o in book.values() if o.number not in settled]
    for number, group in list(settled.items()):
        doc, order = group[0], book[number]
        if len(group) > 1 or len(doc.refs) > 1 or not doc.name_key or doc.name_key == order.name_key:
            continue
        rivals = [o.number for o, evidence in _similar_orders(doc, order, open_orders) if len(evidence) == 3]
        if rivals:
            del settled[number]
            numbers = (number, *rivals)
            issues.append(_issue(book, "ambiguous", CHECK, "several_orders", [doc], numbers, doc.amount - claim(numbers),
                                 facts={"kind": kind, "reference": doc.reference, "payer": doc.customer}))

    # Rule 3: suggestions for a person, never a match.
    open_orders = [o for o in book.values() if o.number not in settled]
    wrong_amount: dict[str, list[Doc]] = defaultdict(list)
    for doc in sorted(left_over, key=lambda d: d.row):
        own = doc.refs[0] if doc.refs else None
        candidates = _similar_orders(doc, book.get(own), open_orders)
        groups = [] if candidates else _order_groups(doc, own, open_orders)
        facts = {"kind": kind, "reference": doc.reference, "payer": doc.customer}

        if len(candidates) == 1:
            order, evidence = candidates[0]
            issues.append(_issue(book, "mistyped_reference", CHECK, "mistyped" if doc.digits else "no_reference",
                                 [doc], (order.number,), doc.amount - claim((order.number,)),
                                 facts=facts | {"evidence": evidence}))
        elif candidates:
            numbers = tuple(o.number for o, _ in candidates)
            issues.append(_issue(book, "ambiguous", CHECK, "several_orders", [doc], numbers,
                                 doc.amount - claim(numbers), facts=facts))
        elif len(groups) == 1:
            numbers = groups[0]
            issues.append(_issue(book, "combined_payment", CHECK, "sum_fits", [doc], numbers,
                                 doc.amount - claim(numbers), facts=facts))
        elif groups:
            numbers = tuple(sorted({n for group in groups for n in group}))
            issues.append(_issue(book, "ambiguous", CHECK, "several_sums", [doc], numbers,
                                 doc.amount - claim(numbers), facts=facts))
        elif own is None:
            issues.append(_issue(book, "unknown_order", CHECK, "not_in_export" if doc.found else "no_order_found",
                                 [doc], (), doc.amount, facts=facts))
        elif own not in settled:
            wrong_amount[own].append(doc)
        else:
            first = settled[own][0]
            same = doc.amount == book[own].amount
            name = "double_payment" if kind == "payments" else "duplicate_invoice"
            issues.append(_issue(book, name, PROBLEM if same else CHECK, "same_amount" if same else "other_amount",
                                 [first, doc], (own,), doc.amount, amount=doc.amount,
                                 facts=facts | {"document": doc.number, "first": first.number}))

    # What rule 3 could not explain is a definite difference.
    for number, group in wrong_amount.items():
        got, order = sum(d.amount for d in group), book[number]
        if got == order.amount and number not in claimed:
            settled[number] = group  # part payments that add up once a stray document is set aside
            continue
        name = "wrong_payment" if kind == "payments" else "wrong_invoice"
        issues.append(_issue(book, name, PROBLEM, "more" if got > order.amount else "less", group, (number,),
                             got - claim((number,)), amount=abs(got - order.amount),
                             facts={"expected": order.amount, "got": got}))
    for order in open_orders:
        if order.number in claimed or order.number in settled:
            continue
        name = "missing_payment" if kind == "payments" else "missing_invoice"
        due = order.date + timedelta(days=max(rules.card_max_days, rules.bank_max_days))
        too_early = last_payout is not None and due > last_payout
        issues.append(_issue(book, name, CHECK if too_early else PROBLEM, "not_due" if too_early else "missing", [],
                             (order.number,), -claim((order.number,)), amount=order.amount,
                             facts={"due": due, "last_payout": last_payout}))
    return settled, issues


def _similar_orders(doc: Doc, own: Order | None, open_orders: list[Order]) -> list[tuple[Order, tuple[str, ...]]]:
    """Open orders that share at least two of: amount, name, almost the same number.

    If the reference is itself a valid order number (`own`), more is needed to doubt it: the amount
    must be one of the two, and if the name fits `own`, it must fit the other order as well.
    Only the candidates with the most evidence are returned; a tie returns all of them.
    """
    found = []
    for order in open_orders:
        if order is own or not _plausible_date(doc, order):
            continue
        evidence = []
        if doc.amount == order.amount:
            evidence.append("amount")
        if doc.name_key and doc.name_key == order.name_key:
            evidence.append("name")
        if any(one_typo_apart(d, _digits(order.number)) for d in doc.digits):
            evidence.append("number")
        name_fits_own = own is not None and doc.name_key == own.name_key
        if own is not None and ("amount" not in evidence or (name_fits_own and "name" not in evidence)):
            continue
        if len(evidence) >= 2:
            found.append((order, tuple(evidence)))
    most = max((len(evidence) for _, evidence in found), default=0)
    return [(order, evidence) for order, evidence in found if len(evidence) == most]


def _order_groups(doc: Doc, own: str | None, open_orders: list[Order]) -> list[tuple[str, ...]]:
    """Groups of open orders from the same customer whose sum is exactly the document amount."""
    if not doc.name_key:
        return []
    same_name = [o for o in open_orders if o.name_key == doc.name_key and _plausible_date(doc, o)][:10]
    return [
        tuple(o.number for o in group)
        for size in range(2, MAX_COMBINED_ORDERS + 1)
        for group in combinations(same_name, size)
        if sum(o.amount for o in group) == doc.amount and (own is None or own in [o.number for o in group])
    ]


def _plausible_date(doc: Doc, order: Order) -> bool:
    return 0 <= (doc.date - order.date).days <= SEARCH_DAYS


# --- the other checks -------------------------------------------------------------------------------


def _compare_refunds(book, refunds: list[Doc], credit_notes: list[Doc]) -> tuple[list[Issue], Decimal]:
    """Money paid back must have a credit note over the same amount."""
    by_order: dict[str, tuple[list[Doc], list[Doc]]] = defaultdict(lambda: ([], []))
    issues, documented = [], ZERO
    for side, docs in enumerate((refunds, credit_notes)):
        for doc in docs:
            if len(doc.refs) == 1:
                by_order[doc.refs[0]][side].append(doc)
            else:
                kind = "refunds" if side == 0 else "credit_notes"
                issues.append(_issue(book, "unknown_order", CHECK, "not_in_export", [doc], (), doc.amount,
                                     facts={"kind": kind, "reference": doc.reference, "payer": doc.customer}))
    for number, (back, notes) in by_order.items():
        refunded, credited = -sum(d.amount for d in back), -sum(d.amount for d in notes)
        if refunded == credited:
            documented += refunded
            continue
        reason = "no_credit_note" if not notes else "no_refund" if not back else "amounts_differ"
        issues.append(Issue(
            "refund_mismatch", PROBLEM, reason, abs(refunded - credited), (number,),
            tuple(d.number for d in back + notes), _sources(book, (number,), back + notes),
            payout_diff=Decimal(-refunded), invoice_diff=Decimal(-credited),
            facts={"refunded": refunded, "credited": credited},
        ))
    return issues, documented


def _late_payouts(book, paid: dict[str, list[Doc]], rules: Rules) -> list[Issue]:
    orders_of: dict[Doc, list[str]] = defaultdict(list)
    for number, docs in paid.items():
        for doc in docs:
            orders_of[doc].append(number)
    issues = []
    for doc, numbers in orders_of.items():
        limit = rules.card_max_days if doc.channel == rules.card_channel else rules.bank_max_days
        days = (doc.date - max(book[n].date for n in numbers)).days
        if days > limit:
            issues.append(_issue(book, "late_payout", PROBLEM, "late", [doc], tuple(numbers), ZERO,
                                 amount=doc.amount, facts={"days": days, "limit": limit, "date": doc.date}))
    return issues


def _fee_differences(book, docs: list[Doc], rules: Rules) -> list[Issue]:
    issues = []
    for doc in docs:
        is_card_payment = doc.channel == rules.card_channel and doc.amount > 0
        percent = rules.card_fee_percent if is_card_payment else ZERO
        expected = (doc.amount * percent / 100).quantize(CENT, ROUND_HALF_UP)
        if doc.amount - doc.fee != doc.net:
            issues.append(_issue(book, "fee_difference", CHECK, "row_does_not_add_up", [doc], doc.refs, ZERO,
                                 amount=abs(doc.amount - doc.fee - doc.net),
                                 facts={"gross": doc.amount, "fee": doc.fee, "net": doc.net}))
        if abs(doc.fee - expected) > rules.fee_tolerance:
            issues.append(_issue(book, "fee_difference", PROBLEM, "more" if doc.fee > expected else "less", [doc],
                                 doc.refs, ZERO, amount=abs(doc.fee - expected),
                                 facts={"expected": expected, "got": doc.fee, "percent": percent}))
    return issues


def _unreadable_rows(table: Table) -> list[Issue]:
    kind, issues = table.source.kind, []
    for row, column, value in table.rejected.iter_rows():
        reason = {"currency": "other_currency", "number": "repeated_number"}.get(column) if value else None
        issues.append(Issue("unreadable_row", CHECK, reason or "unreadable", ZERO, sources=((kind, row),),
                            facts={"column": table.source.columns[column], "value": value}))
    return issues


# --- one line per order -------------------------------------------------------------------------------


def _order_table(book, paid, billed, refunds, credit_notes, issues) -> pl.DataFrame:
    status = dict.fromkeys(book, OK)
    types: dict[str, list[str]] = defaultdict(list)
    for issue in issues:
        for number in issue.orders:
            types[number].append(issue.type)
            if status[number] != PROBLEM:  # a certain difference outranks an uncertain one
                status[number] = issue.status

    def total(docs: list[Doc], number: str) -> Decimal:
        # A payment that covers several orders counts for this order with the order's own amount.
        return sum((book[number].amount if len(d.refs) > 1 else d.amount for d in docs), ZERO)

    money = pl.Decimal(18, 2)
    back = [d for d in refunds + credit_notes if len(d.refs) == 1]
    return pl.DataFrame(
        [
            {
                "row": o.row,
                "number": o.number,
                "date": o.date,
                "customer": o.customer,
                "amount": o.amount,
                "paid": total(paid[o.number], o.number) if o.number in paid else None,
                "invoiced": total(billed[o.number], o.number) if o.number in billed else None,
                "status": status[o.number],
                "types": sorted(set(types[o.number])),
            }
            for o in book.values()
        ],
        schema={"row": pl.Int64, "number": pl.String, "date": pl.Date, "customer": pl.String, "amount": money,
                "paid": money, "invoiced": money, "status": pl.String, "types": pl.List(pl.String)},
    ).join(
        pl.DataFrame(
            {"number": [d.refs[0] for d in back], "kind": [d.kind for d in back], "value": [d.amount for d in back]},
            schema={"number": pl.String, "kind": pl.String, "value": money},
        ).group_by("number").agg(
            pl.col("value").filter(pl.col("kind") == "payouts").sum().alias("refunded"),
            pl.col("value").filter(pl.col("kind") == "invoices").sum().alias("credited"),
        ),
        on="number", how="left", maintain_order="left",
    )


# --- small helpers --------------------------------------------------------------------------------------


def _docs(table: Table, book: dict[str, Order], rules: Rules) -> list[Doc]:
    pattern = re.compile(rf"{re.escape(rules.order_prefix)}[\s\-_/]*(\d{{{rules.order_digits}}})(?!\d)", re.IGNORECASE)
    longer = re.compile(rf"\d{{{rules.order_digits - 1},{rules.order_digits + 1}}}")
    docs = []
    for r in table.rows.iter_rows(named=True):
        found = tuple(dict.fromkeys(f"{rules.order_prefix}-{digits}" for digits in pattern.findall(r["reference"])))
        docs.append(Doc(
            kind=table.source.kind, row=r["row"], number=r["number"], date=r["date"], customer=r["customer"],
            amount=r["amount"], name_key=name_key(r["customer"]), reference=r["reference"], found=found,
            refs=tuple(n for n in found if n in book),
            digits=tuple(run for run in re.findall(r"\d+", r["reference"]) if longer.fullmatch(run)),
            channel=r.get("channel", ""), fee=r.get("fee", ZERO), net=r.get("net", ZERO),
        ))
    return docs


def _issue(book, type_: str, status: str, reason: str, docs: list[Doc], orders: tuple[str, ...], diff: Decimal,
           amount: Decimal | None = None, facts: dict | None = None) -> Issue:
    is_invoice = type_ in ("missing_invoice", "wrong_invoice") or bool(docs and docs[0].kind == "invoices")
    return Issue(
        type_, status, reason, abs(docs[0].amount) if amount is None else amount, tuple(orders),
        tuple(d.number for d in docs), _sources(book, orders, docs),
        payout_diff=ZERO if is_invoice else diff, invoice_diff=diff if is_invoice else ZERO, facts=facts or {},
    )


def _sources(book, orders, docs: list[Doc]) -> tuple[tuple[str, int], ...]:
    return tuple(("orders", book[n].row) for n in orders) + tuple((d.kind, d.row) for d in docs)


def _digits(number: str) -> str:
    return number.rsplit("-", 1)[-1]


def name_key(name: str) -> str:
    """'KOVACS ANNA' and 'Kovács Anna' are the same person; the order of the words does not matter."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return " ".join(sorted(re.findall(r"[a-z0-9]+", plain.lower())))


def one_typo_apart(a: str, b: str) -> bool:
    """One digit changed, missing or extra, or two neighbours swapped."""
    if len(a) == len(b):
        wrong = [i for i in range(len(a)) if a[i] != b[i]]
        if len(wrong) == 2:
            i, j = wrong
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return len(wrong) == 1
    short, long = sorted((a, b), key=len)
    return len(long) - len(short) == 1 and any(long[:i] + long[i + 1 :] == short for i in range(len(long)))
