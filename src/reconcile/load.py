"""Reads the three exports into typed Polars tables.

Every row keeps its row number in the source file. A cell that cannot be read exactly is never
repaired or skipped quietly: the row goes to `rejected` and ends up in the report.
"""

import csv
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

import openpyxl
import polars as pl

from .config import SetupError, Source

MONEY = pl.Decimal(18, 2)
MONEY_COLUMNS = ("amount", "fee", "net")


@dataclass(frozen=True)
class Table:
    source: Source
    header: list[str]
    raw: list[list[str]]  # every data row as text, exactly as in the file; raw[0] is row 2
    rows: pl.DataFrame  # the readable rows, typed
    rejected: pl.DataFrame  # row number, column and value of what could not be read

    def raw_row(self, row_number: int) -> list[str]:
        return self.raw[row_number - 2]


def load_table(source: Source, currency: str) -> Table:
    if not source.path.exists():
        raise SetupError(f"File not found: {source.path}")
    is_excel = source.path.suffix.lower() in (".xlsx", ".xlsm")
    header, raw = _read_excel(source) if is_excel else _read_csv(source)

    missing = [name for name in source.columns.values() if name not in header]
    if missing:
        raise SetupError(
            f"{source.path.name}: column not found: {', '.join(missing)}\n"
            f"Columns in the file: {', '.join(header)}\n"
            f"Fix the names under [{source.kind}.columns] in config.toml "
            f"(or the encoding / separator, if the names above look garbled)."
        )

    positions = {field: header.index(name) for field, name in source.columns.items()}
    filled = [(i, cells) for i, cells in enumerate(raw, 2) if any(cell.strip() for cell in cells)]
    text = pl.DataFrame(
        {"row": [i for i, _ in filled]}
        | {field: [cells[at].strip() for _, cells in filled] for field, at in positions.items()},
        schema={"row": pl.Int64} | dict.fromkeys(positions, pl.String),
    )
    return Table(source, header, raw, *_typed(text, source, currency))


def _typed(text: pl.DataFrame, source: Source, currency: str) -> tuple[pl.DataFrame, pl.DataFrame]:
    money = [c for c in MONEY_COLUMNS if c in text.columns]
    typed = text.with_columns(
        *[parse_money(pl.col(c), source.decimal).alias(c) for c in money],
        parse_date(pl.col("date"), source.date_formats).alias("date"),
    )
    problems = {c: typed[c].is_null() for c in [*money, "date"]}
    problems["number"] = (text["number"] == "") | ~text["number"].is_first_distinct()
    problems["currency"] = text["currency"].str.to_uppercase() != currency.upper()

    # One line per bad row: its first unreadable column and the original text.
    first_problem = pl.coalesce(*[pl.when(bad).then(pl.lit(column)) for column, bad in problems.items()])
    checked = typed.with_columns(first_problem.alias("column"))
    rejected = checked.filter(pl.col("column").is_not_null()).select("row", "column")
    rejected = rejected.with_columns(
        value=pl.Series([text.row(by_predicate=pl.col("row") == r, named=True)[c] for r, c in rejected.iter_rows()],
                        dtype=pl.String)
    )
    return checked.filter(pl.col("column").is_null()).drop("column", "currency"), rejected


def parse_money(text: pl.Expr, decimal: str) -> pl.Expr:
    """Text to exact decimal. Anything not written in the configured style becomes null.

    With decimal="," the text "12990.00" is refused, not read as 1 299 000.
    """
    thousands = "." if decimal == "," else ","
    clean = text.str.replace_all(r"[\s\u00a0\u202f]+", " ").str.replace("\u2212", "-", literal=True)
    clean = clean.str.replace(r"(?i) ?(Ft|HUF)$", "")
    sep, dec = f"[ {thousands}]", f"\\{decimal}"
    valid = clean.str.contains(rf"^-?(\d+|\d{{1,3}}({sep}\d{{3}})+)({dec}\d{{1,2}})?$")
    plain = clean.str.replace_all(sep, "").str.replace(decimal, ".", literal=True)
    return pl.when(valid).then(plain).cast(MONEY, strict=False)


def parse_date(text: pl.Expr, formats: list[str]) -> pl.Expr:
    """Only the configured formats are tried, so 05/11 is never guessed to be May or November."""
    clean = text.str.replace_all(r"\s", "")
    date = pl.coalesce(*[clean.str.to_date(f.replace(" ", ""), strict=False) for f in formats])
    return pl.when(date.dt.year().is_between(2000, 2099)).then(date)


def _read_csv(source: Source) -> tuple[list[str], list[list[str]]]:
    # The csv module (not pl.read_csv) keeps blank rows, so row numbers match the file in Excel.
    encoding = "utf-8-sig" if source.encoding.lower().replace("-", "") == "utf8" else source.encoding
    try:
        with open(source.path, encoding=encoding, newline="") as f:
            rows = list(csv.reader(f, delimiter=source.separator))
    except (UnicodeDecodeError, LookupError) as error:
        raise SetupError(f"{source.path.name}: cannot be read with encoding {source.encoding!r} ({error})") from error
    return _split_header(rows, source)


def _read_excel(source: Source) -> tuple[list[str], list[list[str]]]:
    book = openpyxl.load_workbook(source.path, data_only=True)
    if source.sheet and source.sheet not in book.sheetnames:
        raise SetupError(f"{source.path.name}: no sheet {source.sheet!r}. Sheets: {', '.join(book.sheetnames)}")
    sheet = book[source.sheet] if source.sheet else book.worksheets[0]
    rows = [[_cell_text(value, source) for value in row] for row in sheet.iter_rows(min_row=1, values_only=True)]
    return _split_header(rows, source)


def _cell_text(value: object, source: Source) -> str:
    """Real Excel numbers and dates become text in the configured style, then follow the same path."""
    if value is None:
        return ""
    if isinstance(value, dt.datetime | dt.date):
        return value.strftime(source.date_formats[0])
    if isinstance(value, float):
        exact = Decimal(repr(value))
        rounded = round(exact, 2)
        # Excel stores 0.1 + 0.2 as 0.30000000000000004: drop that noise, but nothing larger.
        value = rounded if abs(exact - rounded) < Decimal("0.000001") else exact
        return f"{value:f}".replace(".", source.decimal)
    return str(value)


def _split_header(rows: list[list[str]], source: Source) -> tuple[list[str], list[list[str]]]:
    if not rows:
        raise SetupError(f"{source.path.name}: the file is empty")
    header = [name.strip() for name in rows[0]]
    width = len(header)
    return header, [(row + [""] * width)[:width] if len(row) <= width else row for row in rows[1:]]
