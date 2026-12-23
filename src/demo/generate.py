"""Creates one month of synthetic exports with planted errors.

Shares no code with the reconcile package on purpose: a bug in a shared helper would
otherwise hide itself on both sides.
"""

import csv
import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import xlsxwriter

MONTH_START = dt.date(2026, 11, 1)
DAYS = 30
FIRST_ORDER = 10001
CARD_FEE = Decimal("0.014")
CARD_MAX_DAYS, BANK_MAX_DAYS = 5, 8

ORDERS_FILE = "rendelesek_2026-11.csv"
PAYOUTS_FILE = "payouts_2026-11.csv"
INVOICES_FILE = "szamlak_2026-11.xlsx"
PLANTED_FILE = "planted_errors.csv"
HARMLESS_FILE = "harmless_lookalikes.csv"

FAMILY = (
    "Kovács Szabó Tóth Horváth Varga Kiss Molnár Németh Farkas Balogh Papp Takács Juhász Lakatos "
    "Mészáros Oláh Simon Rácz Fekete Szilágyi Török Fehér Balázs Gál Kőszegi Szűcs Pintér Fodor "
    "Őri Csányi Bíró Lukács Gulyás Sipos Hegedűs Vörös Erdős Győri Zöldi Csűrös"
).split()
GIVEN = (
    "Anna Bence Csilla Dániel Eszter Ferenc Gergő Hanna István Judit Katalin László Márta Norbert "
    "Orsolya Péter Réka Sándor Tímea Viktor Zsófia Ákos Édua Gyöngyi Jenő Kristóf Lívia Máté "
    "Nóra Győző Ödön Piroska Róbert Szilvia Tünde Zoltán Zsuzsanna Bálint Boglárka Fanni"
).split()
PRICES = [Decimal(p) for p in (1290, 1990, 2490, 3490, 4290, 4990, 6990, 8490, 9990, 12490, 14990, 19900, 24990, 39900)]


@dataclass
class Order:
    number: str
    date: dt.date
    customer: str
    amount: Decimal
    channel: str
    payouts: list[dict] = field(default_factory=list)
    invoices: list[dict] = field(default_factory=list)


@dataclass
class DemoData:
    orders: list[Order]
    payouts: list[dict]
    invoices: list[dict]
    planted: list[dict]
    harmless: list[dict]


def build(seed: int = 2026, n_orders: int = 1500) -> DemoData:
    return _Builder(seed, n_orders).build()


class _Builder:
    def __init__(self, seed: int, n_orders: int):
        self.rng = random.Random(seed)
        self.orders = self._clean_month(n_orders)
        self.unused = self.orders.copy()
        self.rng.shuffle(self.unused)
        self.loose_payouts: list[dict] = []
        self.planted: list[dict] = []
        self.harmless: list[dict] = []

    # --- a month without errors ---------------------------------------------------------

    def _clean_month(self, n_orders: int) -> list[Order]:
        rng = self.rng
        customers = [f"{rng.choice(FAMILY)} {rng.choice(GIVEN)}" for _ in range(n_orders * 2 // 3)]
        dates = sorted(MONTH_START + dt.timedelta(days=rng.randrange(DAYS)) for _ in range(n_orders))
        orders = []
        for i, date in enumerate(dates):
            goods = sum(rng.choices(PRICES, k=rng.choice([1, 1, 2, 2, 3, 4])), Decimal(0))
            amount = goods if goods >= 30000 else goods + 1490  # delivery is free above 30 000
            channel = rng.choices(["card", "bank"], [6, 4])[0]
            order = Order(f"WS-{FIRST_ORDER + i}", date, rng.choice(customers), amount, channel)
            order.payouts = [self._payout(order)]
            order.invoices = [self._invoice(order)]
            orders.append(order)
        return orders

    def _payout(self, order: Order, amount: Decimal | None = None, days: int | None = None) -> dict:
        amount = order.amount if amount is None else amount
        if days is None:
            days = self.rng.randint(1, 4) if order.channel == "card" else self.rng.randint(0, 6)
        card = order.channel == "card"
        fee = (amount * CARD_FEE).quantize(Decimal("0.01"), ROUND_HALF_UP) if card and amount > 0 else Decimal(0)
        return {
            "date": order.date + dt.timedelta(days=days),
            "channel": order.channel,
            "payer": "" if card else self._bank_spelling(order.customer),
            "reference": order.number if card else self._bank_reference(order.number),
            "gross": amount,
            "fee": fee,
        }

    def _invoice(self, order: Order, amount: Decimal | None = None, days: int | None = None) -> dict:
        reference = order.number
        if self.rng.random() < 0.05:  # harmless typing habits
            reference = self.rng.choice([reference.lower(), reference.replace("-", " "), f" {reference} "])
        return {
            "date": order.date + dt.timedelta(days=self.rng.randint(0, 1) if days is None else days),
            "customer": order.customer,
            "reference": reference,
            "gross": order.amount if amount is None else amount,
        }

    def _bank_spelling(self, name: str) -> str:
        """Bank exports often drop accents and use capitals."""
        if self.rng.random() < 0.5:
            return name
        return name.upper().translate(str.maketrans("ÁÉÍÓÖŐÚÜŰ", "AEIOOOUUU"))

    def _bank_reference(self, number: str) -> str:
        return self.rng.choice(
            [number, number, number, number.lower(), number.replace("-", ""), f"Rendelés: {number}",
             f"{number} köszönöm", number.replace("-", " ")]
        )

    # --- picking orders to change ---------------------------------------------------------

    def _take(self, channel: str | None = None, last_day: int = 30, first_day: int = 1) -> Order:
        for i, order in enumerate(self.unused):
            if (channel is None or order.channel == channel) and first_day <= order.date.day <= last_day:
                return self.unused.pop(i)
        raise RuntimeError("Not enough orders left to plant errors in")

    def _take_group(self, size: int) -> list[Order]:
        """Orders placed within two days, all rewritten to one customer paying by bank transfer."""
        first = self._take("bank", 25)
        near = [o for o in self.unused if o.channel == "bank" and 0 <= (o.date - first.date).days <= 2]
        group = sorted([first, *near[: size - 1]], key=lambda o: o.number)
        for order in group:
            if order is not first:
                self.unused.remove(order)
            order.customer = first.customer
            order.invoices = [self._invoice(order)]
        return group

    def _plant(self, kind: str, status: str, orders: list[Order], amount: Decimal, document: dict | None = None):
        self.planted.append({"type": kind, "status": status, "orders": orders, "amount": amount, "document": document})

    def _note_harmless(self, kind: str, orders: list[Order]):
        self.harmless.append({"type": kind, "orders": orders})

    # --- the errors -------------------------------------------------------------------------

    def build(self) -> DemoData:
        self._plant_errors()
        self._add_harmless_lookalikes()

        payouts = [p for o in self.orders for p in o.payouts] + self.loose_payouts
        payouts = list({id(p): p for p in payouts}.values())  # one transfer may sit on several orders
        payouts.sort(key=lambda p: p["date"])
        for i, payout in enumerate(payouts, 1):
            payout["id"] = f"TX-{i:06d}"
        invoices = sorted((i for o in self.orders for i in o.invoices), key=lambda i: i["date"])
        for i, invoice in enumerate(invoices, 1):
            invoice["id"] = f"SZ-2026-{i:05d}"
        return DemoData(self.orders, payouts, invoices, self.planted, self.harmless)

    def _plant_errors(self):
        rng = self.rng
        for _ in range(12):
            self._missing_payment(self._take(last_day=25))
        for _ in range(9):
            self._duplicate_invoice(self._take(last_day=25))
        for _ in range(8):
            order = self._take(last_day=22)
            refund = self._part_of(order.amount)
            row = self._payout(order, -refund, rng.randint(7, 14))
            order.payouts.append(row)
            self._plant("refund_mismatch", "problem", [order], refund, row)
        for _ in range(7):
            self._fee_difference(self._take("card"))
        for i in range(6):
            self._wrong_payment(self._take("bank" if i % 2 else "card"))
        for _ in range(5):
            order = self._take()
            wrong = self._miskeyed_amount(order.amount)
            order.invoices = [self._invoice(order, wrong)]
            self._plant("wrong_invoice", "problem", [order], abs(wrong - order.amount), order.invoices[0])
        for i in range(10):
            self._late_payout(self._take("bank" if i % 2 else "card", last_day=14))
        for _ in range(6):
            self._missing_invoice(self._take())
        for _ in range(2):
            order = self._take("bank")
            row = self._payout(order)
            order.payouts.append(row)
            self._plant("double_payment", "problem", [order], order.amount)

        # Uncertain cases: a person has to decide.
        for _ in range(2):  # ordered at the very end of the month: the money may still be on its way
            order = self._take(first_day=29)
            order.payouts = []
            self._plant("missing_payment", "check", [order], order.amount)
        for i in range(10):
            order = self._take("bank")
            row = order.payouts[0]
            row["reference"] = self._mistype(order.number) if i < 8 else rng.choice(["köszönöm", "webshop rendelés"])
            self._plant("mistyped_reference", "check", [order], order.amount, row)
        for _ in range(4):
            order = self._take()
            order.invoices[0]["reference"] = self._mistype(order.number)
            self._plant("mistyped_reference", "check", [order], order.amount, order.invoices[0])
        for i in range(6):
            group = self._take_group(rng.choice([2, 3]))
            total = sum(o.amount for o in group)
            row = self._payout(group[0], total, days=rng.randint(2, 6))
            row["reference"] = group[0].number if i < 4 else "novemberi rendeléseim"
            self._share(row, group)
            self._plant("combined_payment", "check", group, total, row)
        for _ in range(2):
            pair = self._take_group(2)
            pair[1].amount = pair[0].amount
            pair[1].invoices = [self._invoice(pair[1])]
            row = self._payout(pair[0], days=rng.randint(2, 6))
            row["reference"] = "rendelés"
            self._share(row, pair)
            self._plant("ambiguous", "check", pair, row["gross"], row)
        for i in range(4):  # money for orders that are not in this month's export
            stranger = Order(f"WS-{9100 + i * 37:05d}", MONTH_START, f"{rng.choice(FAMILY)} {rng.choice(GIVEN)}",
                             rng.choice(PRICES) + 1490, "bank")
            row = self._payout(stranger)
            self.loose_payouts.append(row)
            self._plant("unknown_order", "check", [], stranger.amount, row)

        # Two separate errors on the same order: both must be found.
        order = self._take("card", last_day=14)
        self._late_payout(order)
        self._duplicate_invoice(order)
        order = self._take("card")
        self._fee_difference(order)
        self._missing_invoice(order)
        order = self._take("bank", last_day=25)
        self._missing_payment(order)
        self._duplicate_invoice(order)

    def _missing_payment(self, order: Order):
        order.payouts = []
        self._plant("missing_payment", "problem", [order], order.amount)

    def _missing_invoice(self, order: Order):
        order.invoices = []
        self._plant("missing_invoice", "problem", [order], order.amount)

    def _duplicate_invoice(self, order: Order):
        copy = self._invoice(order, days=self.rng.randint(1, 12))
        order.invoices.append(copy)
        self._plant("duplicate_invoice", "problem", [order], order.amount, copy)

    def _fee_difference(self, order: Order):
        row = order.payouts[0]
        extra = (row["gross"] * self.rng.choice([Decimal("0.005"), Decimal("0.011"), Decimal("0.02")])).quantize(
            Decimal("0.01"), ROUND_HALF_UP
        )
        row["fee"] += extra
        self._plant("fee_difference", "problem", [order], extra, row)

    def _late_payout(self, order: Order):
        limit = CARD_MAX_DAYS if order.channel == "card" else BANK_MAX_DAYS
        order.payouts = [self._payout(order, days=limit + self.rng.choice([1, 2, 5, 9, 14]))]
        self._plant("late_payout", "problem", [order], order.amount, order.payouts[0])

    def _wrong_payment(self, order: Order):
        wrong = self._miskeyed_amount(order.amount)
        order.payouts = [self._payout(order, wrong)]
        self._plant("wrong_payment", "problem", [order], abs(wrong - order.amount), order.payouts[0])

    # --- things that look odd but are fine: the tool must stay quiet --------------------------

    def _add_harmless_lookalikes(self):
        rng = self.rng
        for _ in range(8):
            order = self._take(last_day=22)
            refund = self._part_of(order.amount)
            order.payouts.append(self._payout(order, -refund, rng.randint(7, 14)))
            order.invoices.append(self._invoice(order, -refund, rng.randint(7, 14)))
            self._note_harmless("refund_with_credit_note", [order])
        for _ in range(6):
            group = self._take_group(2)
            row = self._payout(group[0], sum(o.amount for o in group), days=rng.randint(2, 6))
            row["reference"] = " + ".join(o.number for o in group)
            self._share(row, group)
            self._note_harmless("combined_payment_with_all_references", group)
        for _ in range(5):
            order = self._take()
            part = self._part_of(order.amount)
            order.invoices = [self._invoice(order, part), self._invoice(order, order.amount - part)]
            self._note_harmless("two_part_invoice", [order])
        for _ in range(4):
            order = self._take("bank")
            part = self._part_of(order.amount)
            order.payouts = [self._payout(order, part), self._payout(order, order.amount - part)]
            self._note_harmless("paid_in_two_parts", [order])
        for _ in range(8):
            order = self._take("bank")
            order.payouts[0]["payer"] = f"{rng.choice(FAMILY)} {rng.choice(GIVEN)}"
            self._note_harmless("paid_by_someone_else", [order])
        for i in range(6):
            order = self._take("bank" if i % 2 else "card", last_day=25)
            limit = CARD_MAX_DAYS if order.channel == "card" else BANK_MAX_DAYS
            order.payouts = [self._payout(order, days=limit)]
            self._note_harmless("paid_on_the_last_allowed_day", [order])

    # --- small helpers ------------------------------------------------------------------------

    @staticmethod
    def _share(row: dict, group: list[Order]):
        for order in group:
            order.payouts = [row]

    def _part_of(self, amount: Decimal) -> Decimal:
        return (amount * self.rng.randint(20, 60) / 100).quantize(Decimal(1))

    def _miskeyed_amount(self, amount: Decimal) -> Decimal:
        """Two digits swapped, or the delivery fee forgotten."""
        digits = str(amount)
        swaps = [i for i in range(len(digits) - 1) if digits[i] != digits[i + 1] and digits[i + 1] != "0"]
        if not swaps or self.rng.random() < 0.3:
            return amount - 1490 if amount > 3000 else amount + 1490
        i = self.rng.choice(swaps)
        return Decimal(digits[:i] + digits[i + 1] + digits[i] + digits[i + 2 :])

    def _mistype(self, number: str) -> str:
        """One typing error in the digits. The result may be another, existing order number."""
        digits = number.removeprefix("WS-")
        i = self.rng.randrange(1, 4)
        kind = self.rng.choice(["swap", "change", "drop", "extra"])
        if kind == "swap" and digits[i] != digits[i + 1]:
            digits = digits[:i] + digits[i + 1] + digits[i] + digits[i + 2 :]
        elif kind == "drop":
            digits = digits[:i] + digits[i + 1 :]
        elif kind == "extra":
            digits = digits[:i] + digits[i] + digits[i:]
        else:
            digits = digits[:i] + str((int(digits[i]) + self.rng.randint(1, 9)) % 10) + digits[i + 1 :]
        return f"WS-{digits}"


# --- writing the files -------------------------------------------------------------------------


def _hu(amount: Decimal) -> str:
    return f"{amount:,.2f}".replace(",", " ").replace(".", ",")


def write_inputs(data: DemoData, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)

    # Hungarian webshop export: Windows-1250, semicolons, "12 990,00", "2026.11.05."
    with open(folder / ORDERS_FILE, "w", encoding="windows-1250", newline="") as f:
        out = csv.writer(f, delimiter=";")
        out.writerow(["Rendelésszám", "Rendelés dátuma", "Vevő neve", "Fizetési mód", "Bruttó végösszeg", "Pénznem"])
        for o in data.orders:
            method = "Bankkártya" if o.channel == "card" else "Átutalás"
            out.writerow([o.number, f"{o.date:%Y.%m.%d.}", o.customer, method, _hu(o.amount), "HUF"])

    # International payout export: UTF-8, commas, "12,990.00", "05/11/2026"
    with open(folder / PAYOUTS_FILE, "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f)
        out.writerow(["transaction_id", "payout_date", "channel", "payer_name", "reference",
                      "gross_amount", "fee", "net_amount", "currency"])
        for p in data.payouts:
            out.writerow([p["id"], f"{p['date']:%d/%m/%Y}", p["channel"], p["payer"], p["reference"],
                          f"{p['gross']:,.2f}", f"{p['fee']:,.2f}", f"{p['gross'] - p['fee']:,.2f}", "HUF"])

    # Invoicing program: a real Excel file, with some cells typed in by hand as text
    book = xlsxwriter.Workbook(folder / INVOICES_FILE)
    book.set_properties({"created": dt.datetime(2026, 12, 11)})  # keeps the file identical on every run
    sheet = book.add_worksheet("Számlák")
    date_format = book.add_format({"num_format": "yyyy.mm.dd."})
    money = book.add_format({"num_format": "#,##0.00"})
    sheet.write_row(0, 0, ["Számlaszám", "Kiállítás dátuma", "Vevő", "Hivatkozás", "Bruttó összeg", "Deviza"])
    for row, i in enumerate(data.invoices, 1):
        sheet.write(row, 0, i["id"])
        if row % 11 == 0:
            sheet.write_string(row, 1, f"{i['date']:%Y. %m. %d.}")
            sheet.write_string(row, 4, _hu(i["gross"]))
        else:
            sheet.write_datetime(row, 1, dt.datetime.combine(i["date"], dt.time()), date_format)
            sheet.write_number(row, 4, float(i["gross"]), money)
        sheet.write(row, 2, i["customer"])
        sheet.write(row, 3, i["reference"])
        sheet.write(row, 5, "HUF")
    sheet.set_column(0, 5, 20)
    book.close()


def write_answers(data: DemoData, folder: Path):
    """The planted error list lives outside the input folder; only the scoring reads it."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / PLANTED_FILE, "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f)
        out.writerow(["type", "expected_status", "orders", "amount", "document"])
        for p in data.planted:
            document = p["document"]["id"] if p["document"] else ""
            out.writerow([p["type"], p["status"], " ".join(o.number for o in p["orders"]), f"{p['amount']:.2f}", document])
    with open(folder / HARMLESS_FILE, "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f)
        out.writerow(["type", "orders"])
        for h in data.harmless:
            out.writerow([h["type"], " ".join(o.number for o in h["orders"])])
