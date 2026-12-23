"""Writes the Excel report.

The three source files are copied into the report as text sheets where row N is row N of the original
file, so a link can jump to the exact row (Excel cannot link into a row of a CSV file).
Totals on the summary are live formulas over the other sheets.
"""

import datetime as dt
import os
from pathlib import Path

import xlsxwriter
from xlsxwriter.exceptions import FileCreateError
from xlsxwriter.utility import xl_col_to_name, xl_rowcol_to_cell

from .config import Config, SetupError
from .load import Table
from .match import CHECK, OK, PROBLEM, ZERO, Result
from .texts import SOURCE, STATUS, STATUS_MEANING, TYPES, explain

SUMMARY, ISSUES, ORDERS = "Összefoglaló", "Eltérések", "Minden rendelés"
COPIES = {"orders": "Rendelések (fájl)", "payouts": "Kifizetések (fájl)", "invoices": "Számlák (fájl)"}
MONTHS = ("január február március április május június július augusztus szeptember október november december").split()

INK, MUTED, LINE, HEAD = "#1F2D3A", "#5F6B76", "#D5DBE0", "#22404F"
COLORS = {OK: ("#E4F1E8", "#1D6B3A"), PROBLEM: ("#FAE3DF", "#A1301F"), CHECK: ("#FFF1CF", "#7D5600")}


def spaced(value, unit: str = " Ft") -> str:
    """Number format that shows 12 990 on every computer, not 12,990 on an English one.

    Whole units are shown; the cell itself keeps the exact value.
    """
    size = abs(value)
    digits = "# ### ##0" if size >= 1_000_000 else "# ##0" if size >= 1000 else "0"
    return f'{digits}"{unit}"'


def unused_path(path: Path, now: dt.datetime) -> Path:
    """The path itself, or a name with the date and time if a report is already there."""
    candidate, attempt = path, 1
    while candidate.exists():
        again = f"_{attempt}" if attempt > 1 else ""
        candidate = path.with_name(f"{path.stem}_{now:%Y-%m-%d_%H-%M-%S}{again}{path.suffix}")
        attempt += 1
    return candidate


def write_report(config: Config, tables: dict[str, Table], result: Result) -> Path:
    """Writes a new file and returns its path. An existing report is never overwritten."""
    path = unused_path(config.report_path, dt.datetime.now())
    path.parent.mkdir(parents=True, exist_ok=True)
    book = xlsxwriter.Workbook(path)
    book.formats[0].set_font_name("Arial")
    book.formats[0].set_font_size(10)
    writer = _Writer(book, config, tables, result)
    writer.summary()
    writer.issue_list()
    writer.order_list()
    for table in tables.values():
        writer.source_copy(table)
    try:
        book.close()
    except FileCreateError as error:
        raise SetupError(f"Cannot write {path}. Check that the folder is writable.") from error
    return path


class _Writer:
    def __init__(self, book: xlsxwriter.Workbook, config: Config, tables: dict[str, Table], result: Result):
        self.book, self.config, self.tables, self.result = book, config, tables, result
        self.cache: dict[tuple, object] = {}
        self.sheets = {name: book.add_worksheet(name) for name in (SUMMARY, ISSUES, ORDERS, *COPIES.values())}
        for sheet in self.sheets.values():
            sheet.hide_gridlines(2)
        self.issue_last = len(result.issues) + 1  # last row of the issue list, counted as in Excel
        self.order_last = result.orders.height + 1

    def style(self, **options):
        key = tuple(sorted(options.items()))
        if key not in self.cache:
            base = {"font_name": "Arial", "font_size": 10, "font_color": INK, "valign": "vcenter"}
            self.cache[key] = self.book.add_format(base | options)
        return self.cache[key]

    # --- page 1: summary ----------------------------------------------------------------------------

    def summary(self):
        sheet, config = self.sheets[SUMMARY], self.config
        sheet.set_column("A:A", 2)
        sheet.set_column("B:G", 16)
        sheet.set_column("H:H", 2)
        year, month = config.month.split("-")
        sheet.set_row(1, 30)
        sheet.merge_range("B2:G2", f"Havi egyeztetés: {year}. {MONTHS[int(month) - 1]}",
                          self.style(font_size=20, bold=True, font_color=HEAD))
        sheet.merge_range("B3:G3", config.shop_name, self.style(font_color=MUTED))

        self._status_cards(sheet, top=4)
        row = self._found_table(sheet, top=9)
        row = self._total_table(sheet, top=row + 1)
        self._source_line(sheet, row + 1)

        sheet.set_portrait()
        sheet.set_paper(9)  # A4
        sheet.set_margins(left=0.5, right=0.5, top=0.5, bottom=0.5)
        sheet.center_horizontally()
        sheet.print_area(0, 0, row + 5, 7)
        sheet.fit_to_pages(1, 1)
        sheet.activate()

    def _status_cards(self, sheet, top: int):
        orders = self.result.orders
        status_range, amount_range = self._order_range("H"), self._order_range("D")
        for i, status in enumerate((OK, PROBLEM, CHECK)):
            first, last = 1 + 2 * i, 2 + 2 * i
            fill, color = COLORS[status]
            look = {"bg_color": fill, "font_color": color, "align": "center"}
            mine = orders.filter(orders["status"] == status)
            label = STATUS[status]
            sheet.merge_range(top, first, top, last, label, self.style(**look, bold=True, font_size=11))
            sheet.merge_range(top + 1, first, top + 1, last, "", self.style(**look))
            sheet.write_formula(top + 1, first, f'=COUNTIF({status_range},"{label}")',
                                self.style(**look, bold=True, font_size=26, num_format=spaced(mine.height, " db")), mine.height)
            sheet.merge_range(top + 2, first, top + 2, last, "", self.style(**look))
            total = mine["amount"].sum() or ZERO
            sheet.write_formula(top + 2, first, f'=SUMIFS({amount_range},{status_range},"{label}")',
                                self.style(**look, num_format=spaced(total)), float(total))
            sheet.merge_range(top + 3, first, top + 3, last, STATUS_MEANING[status],
                              self.style(**look, font_size=9, text_wrap=True, valign="top"))
        sheet.set_row(top, 22)
        sheet.set_row(top + 1, 38)
        sheet.set_row(top + 3, 30)

    def _found_table(self, sheet, top: int) -> int:
        self._heading(sheet, top, "Mit találtunk?")
        head = self.style(bold=True, font_color="white", bg_color=HEAD)
        number_head = self.style(bold=True, font_color="white", bg_color=HEAD, align="right")
        sheet.merge_range(top + 1, 1, top + 1, 2, "Típus", head)
        sheet.write(top + 1, 3, "Állapot", head)
        sheet.write(top + 1, 4, "Darab", number_head)
        sheet.write(top + 1, 5, "Érintett összeg", number_head)
        sheet.write(top + 1, 6, "Részletek", self.style(bold=True, font_color="white", bg_color=HEAD, indent=1))

        groups: dict[tuple[str, str], list[int]] = {}
        for position, issue in enumerate(self.result.issues):
            groups.setdefault((issue.status, issue.type), []).append(position)
        amount = lambda key: sum((self.result.issues[p].amount for p in groups[key]), ZERO)  # noqa: E731
        row = top + 2
        for key in sorted(groups, key=lambda k: (k[0] != PROBLEM, -amount(k))):
            status, type_ = key
            line = {"bottom": 1, "bottom_color": LINE}
            same = f'{self._issue_range("C")},"{TYPES[type_]}",{self._issue_range("B")},"{STATUS[status]}"'
            sheet.merge_range(row, 1, row, 2, TYPES[type_], self.style(**line))
            sheet.write(row, 3, STATUS[status], self.style(**line, font_color=COLORS[status][1], bold=True))
            sheet.write_formula(row, 4, f"=COUNTIFS({same})", self.style(**line), len(groups[key]))
            sheet.write_formula(row, 5, f"=SUMIFS({self._issue_range('D')},{same})",
                                self.style(**line, num_format=spaced(amount(key))), float(amount(key)))
            sheet.write_url(row, 6, f"internal:'{ISSUES}'!A{groups[key][0] + 2}",
                            self.style(**line, font_color="#0B5CAD", underline=1, indent=1), "legnagyobb tétel")
            row += 1
        sheet.merge_range(row, 1, row, 6,
                          "Az érintett összeg nem veszteség: azt mutatja, mekkora tételeket érdemes átnézni. "
                          "Egy rendelésnél több eltérés is lehet.",
                          self.style(font_size=9, font_color=MUTED, italic=True, text_wrap=True))
        sheet.set_row(row, 26)
        return row + 1

    def _total_table(self, sheet, top: int) -> int:
        """Order total + effect of every issue = file total. If not, a row got lost somewhere."""
        totals, issues = self.result.totals, self.result.issues
        self._heading(sheet, top, "Kijön-e a végösszeg?")
        head = self.style(bold=True, font_color="white", bg_color=HEAD)
        number_head = self.style(bold=True, font_color="white", bg_color=HEAD, align="right")
        sheet.merge_range(top + 1, 1, top + 1, 4, "", head)
        sheet.write(top + 1, 5, "Kifizetések", number_head)
        sheet.write(top + 1, 6, "Számlák", number_head)

        def effect(status: str, column: str, side: str):
            formula = f'=SUMIFS({self._issue_range(column)},{self._issue_range("B")},"{STATUS[status]}")'
            return formula, sum((getattr(i, side) for i in issues if i.status == status), ZERO)

        orders = f"=SUM({self._order_range('D')})", totals["orders"]
        refunds = -totals["documented_refunds"]
        first = top + 3  # Excel row number of the first line
        problem = effect(PROBLEM, "I", "payout_diff"), effect(PROBLEM, "J", "invoice_diff")
        check = effect(CHECK, "I", "payout_diff"), effect(CHECK, "J", "invoice_diff")
        expected = [totals["orders"] + problem[s][1] + check[s][1] + refunds for s in (0, 1)]
        lines = [
            ("A havi rendelések összege", orders, orders, {}),
            ("Nem egyező tételek hatása", *problem, {}),
            ("Ellenőrizendő tételek hatása", *check, {}),
            ("Visszatérítések, amelyekről van helyesbítő számla", refunds, refunds, {}),
            ("Ennyinek kell lennie", (f"=SUM(F{first}:F{first + 3})", expected[0]),
             (f"=SUM(G{first}:G{first + 3})", expected[1]), {"bold": True, "top": 1}),
            ("Ennyi van a fájlban", totals["payouts"], totals["invoices"], {"bold": True}),
            ("Megmagyarázatlan különbség", (f"=ROUND(F{first + 5}-F{first + 4},2)", totals["payouts"] - expected[0]),
             (f"=ROUND(G{first + 5}-G{first + 4},2)", totals["invoices"] - expected[1]), {"bold": True}),
        ]
        row = top + 2
        for label, payout, invoice, extra in lines:
            look = {"bottom": 1, "bottom_color": LINE} | extra
            sheet.merge_range(row, 1, row, 4, label, self.style(**look))
            for column, value in ((5, payout), (6, invoice)):
                number = value[1] if isinstance(value, tuple) else value
                self._number(sheet, row, column, value, self.style(**look, num_format=spaced(number)))
            row += 1
        difference = f"F{row}:G{row}"
        for criteria, status in (("==", OK), ("!=", PROBLEM)):
            fill, color = COLORS[status]
            sheet.conditional_format(difference, {"type": "cell", "criteria": criteria, "value": 0,
                                                  "format": self.book.add_format({"bg_color": fill, "font_color": color})})
        muted = {"font_color": MUTED}
        sheet.merge_range(row, 1, row, 4, "Levont kártyadíj összesen", self.style(**muted))
        sheet.write_number(row, 5, float(-totals["fees"]), self.style(**muted, num_format=spaced(totals["fees"])))
        sheet.merge_range(row + 1, 1, row + 1, 4, "Ténylegesen a számlára érkezett (nettó)", self.style(**muted))
        sheet.write_number(row + 1, 5, float(totals["net"]), self.style(**muted, num_format=spaced(totals["net"])))
        return row + 2

    def _source_line(self, sheet, row: int):
        self._heading(sheet, row, "Miből készült?")
        for i, (kind, table) in enumerate(self.tables.items(), 1):
            sheet.merge_range(row + i, 1, row + i, 3, table.source.path.name, self.style())
            used, skipped = table.rows.height, table.rejected.height
            note = f"{used:,} sor".replace(",", "\u00a0") + (f", kihagyva: {skipped}" if skipped else ", mind beolvasva")
            sheet.merge_range(row + i, 4, row + i, 5, note,
                              self.style(font_color=COLORS[PROBLEM][1] if skipped else MUTED, bold=bool(skipped)))
            sheet.write_url(row + i, 6, f"internal:'{COPIES[kind]}'!A1",
                            self.style(font_color="#0B5CAD", underline=1, indent=1), "sorok megnyitása")

    # --- page 2: issues -----------------------------------------------------------------------------------

    def issue_list(self):
        sheet, issues = self.sheets[ISSUES], self.result.issues
        customers = dict(self.result.orders.select("number", "customer").iter_rows())
        links = max((len(i.sources) for i in issues), default=1)
        columns = [("Ssz.", 5), ("Állapot", 14), ("Típus", 25), ("Érintett összeg", 16), ("Rendelés", 12), ("Vevő", 20),
                   ("Mi a gond?", 58), ("Mi a teendő?", 38), ("Hatás a kifizetésekre", 16), ("Hatás a számlákra", 16),
                   *[(f"Forrás {n}", 21) for n in range(1, links + 1)]]
        self._table_header(sheet, columns, numbers=(3, 8, 9))
        top = {"valign": "top", "bottom": 1, "bottom_color": LINE}
        for row, issue in enumerate(issues, 1):
            what, todo = explain(issue)
            fill, color = COLORS[issue.status]
            payer = issue.facts.get("payer", "")
            sheet.write_number(row, 0, row, self.style(**top, font_color=MUTED))
            sheet.write(row, 1, STATUS[issue.status], self.style(**top, bg_color=fill, font_color=color, bold=True))
            sheet.write(row, 2, TYPES[issue.type], self.style(**top, text_wrap=True))
            self._number(sheet, row, 3, issue.amount, self.style(**top, num_format=spaced(issue.amount), bold=True))
            sheet.write(row, 4, "\n".join(issue.orders), self.style(**top, text_wrap=True, indent=1))
            sheet.write(row, 5, customers[issue.orders[0]] if issue.orders else payer, self.style(**top, text_wrap=True))
            sheet.write(row, 6, what, self.style(**top, text_wrap=True))
            sheet.write(row, 7, todo, self.style(**top, text_wrap=True))
            for column, value in ((8, issue.payout_diff), (9, issue.invoice_diff)):
                look = self.style(**top, num_format=spaced(value) if value else '"–"', align="right")
                self._number(sheet, row, column, value, look)
            for n in range(links):
                if n < len(issue.sources):
                    kind, source_row = issue.sources[n]
                    sheet.write_url(row, 10 + n, f"internal:'{COPIES[kind]}'!A{source_row}",
                                    self.style(**top, font_color="#0B5CAD", underline=1, indent=1),
                                    f"{SOURCE[kind]}, {source_row}. sor", "Ugrás a forrásfájl másolatának erre a sorára")
                else:
                    sheet.write_blank(row, 10 + n, None, self.style(**top))
            lines = max(-(-len(what) // 56), -(-len(todo) // 36), len(issue.orders), 1)
            sheet.set_row(row, 13.5 * lines + 4)
        self._finish_table(sheet, len(columns), self.issue_last, freeze_columns=5)
        sheet.print_area(0, 0, self.issue_last - 1, 7)  # on paper the links are no use

    # --- page 3: every order ---------------------------------------------------------------------------------

    def order_list(self):
        sheet = self.sheets[ORDERS]
        first_issue: dict[str, int] = {}
        for position, issue in enumerate(self.result.issues):
            for number in issue.orders:
                first_issue.setdefault(number, position + 2)
        self._table_header(sheet, [("Rendelés", 12), ("Dátum", 12), ("Vevő", 24), ("Rendelés összege", 17), ("Befizetve", 15),
                                   ("Számlázva", 15), ("Visszatérítve", 16), ("Állapot", 16), ("Eltérés", 45), ("Forrás", 20)],
                           numbers=(3, 4, 5, 6))
        link = self.style(font_color="#0B5CAD", underline=1)
        for row, order in enumerate(self.result.orders.iter_rows(named=True), 1):
            fill, color = COLORS[order["status"]]
            sheet.write(row, 0, order["number"], self.style())
            sheet.write_datetime(row, 1, order["date"], self.style(num_format="yyyy.mm.dd.", align="left"))
            sheet.write(row, 2, order["customer"], self.style())
            for column, name in ((3, "amount"), (4, "paid"), (5, "invoiced"), (6, "refunded")):
                if order[name]:
                    self._number(sheet, row, column, order[name], self.style(num_format=spaced(order[name])))
            sheet.write(row, 7, STATUS[order["status"]], self.style(bg_color=fill, font_color=color, bold=True, indent=1))
            if order["number"] in first_issue:
                sheet.write_url(row, 8, f"internal:'{ISSUES}'!A{first_issue[order['number']]}", link,
                                ", ".join(TYPES[t] for t in order["types"]))
            sheet.write_url(row, 9, f"internal:'{COPIES['orders']}'!A{order['row']}", link, f"Rendelés, {order['row']}. sor")
        self._finish_table(sheet, 10, self.order_last, freeze_columns=1)

    # --- copies of the source files ------------------------------------------------------------------------------

    def source_copy(self, table: Table):
        kind = table.source.kind
        sheet = self.sheets[COPIES[kind]]
        issue_of: dict[int, int] = {}
        for position, issue in enumerate(self.result.issues):
            for source_kind, row in issue.sources:
                if source_kind == kind:
                    issue_of.setdefault(row, position + 1)
        width = len(table.header)
        head = self.style(bold=True, font_color="white", bg_color=HEAD)
        sheet.write_row(0, 0, table.header, head)
        sheet.write(0, width, "Eltérés", head)
        link = self.style(font_color="#0B5CAD", underline=1)
        sheet.write_url(0, width + 2, self._external(table.source.path), link, f"Eredeti fájl megnyitása: {table.source.path.name}")
        for index, cells in enumerate(table.raw):
            row = index + 1  # Excel row index + 2 = row number in the source file
            marked = row + 1 in issue_of
            look = self.style(bg_color=COLORS[CHECK][0]) if marked else self.style()
            for column, text in enumerate(cells):
                sheet.write_string(row, column, text, look)
            if marked:
                number = issue_of[row + 1]
                sheet.write_url(row, width, f"internal:'{ISSUES}'!A{number + 1}", link, f"{number}. tétel")
        for column, name in enumerate(table.header):
            longest = max([len(name), *(len(cells[column]) for cells in table.raw if column < len(cells))])
            sheet.set_column(column, column, min(longest, 40) + 3)
        sheet.set_column(width, width, 12)
        sheet.set_column(width + 2, width + 2, 50)
        sheet.ignore_errors({"number_stored_as_text": f"A1:{xl_rowcol_to_cell(len(table.raw), width)}"})
        sheet.freeze_panes(1, 0)

    # --- small helpers ------------------------------------------------------------------------------------------------

    def _external(self, target: Path) -> str:
        try:
            return "external:" + os.path.relpath(target, self.config.report_path.parent)
        except ValueError:  # another drive on Windows
            return f"external:{target}"

    @staticmethod
    def _number(sheet, row: int, column: int, value, style):
        """A plain amount, or a (formula, already computed value) pair."""
        if isinstance(value, tuple):
            sheet.write_formula(row, column, value[0], style, float(value[1]))
        else:
            sheet.write_number(row, column, float(value), style)

    def _issue_range(self, column: str) -> str:
        return f"'{ISSUES}'!${column}$2:${column}${max(self.issue_last, 2)}"

    def _order_range(self, column: str) -> str:
        return f"'{ORDERS}'!${column}$2:${column}${max(self.order_last, 2)}"

    def _heading(self, sheet, row: int, text: str):
        sheet.merge_range(row, 1, row, 6, text, self.style(bold=True, font_size=13, font_color=HEAD))
        sheet.set_row(row, 24)

    def _table_header(self, sheet, columns: list[tuple[str, int]], numbers: tuple[int, ...]):
        head = {"bold": True, "font_color": "white", "bg_color": HEAD, "text_wrap": True}
        for column, (name, width) in enumerate(columns):
            place = {"align": "right"} if column in numbers else {"indent": 1} if column - 1 in numbers else {}
            sheet.write(0, column, name, self.style(**head, **place))
            sheet.set_column(column, column, width)
        sheet.set_row(0, 30)

    @staticmethod
    def _finish_table(sheet, columns: int, last_row: int, freeze_columns: int):
        sheet.freeze_panes(1, freeze_columns)
        sheet.autofilter(f"A1:{xl_col_to_name(columns - 1)}{last_row}")
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        sheet.repeat_rows(0)
