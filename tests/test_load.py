"""Reading Hungarian and international files. What is not certain must be refused, not repaired."""

import datetime as dt
from decimal import Decimal

import openpyxl
import polars as pl
import pytest

from reconcile.config import SetupError, Source
from reconcile.load import load_table, parse_date, parse_money

COLUMNS = {"number": "Szám", "date": "Dátum", "customer": "Vevő", "amount": "Összeg", "currency": "Pénznem"}


def _money(text: str, decimal: str):
    return pl.DataFrame({"t": [text]}).select(parse_money(pl.col("t"), decimal)).item()


def _date(text: str, *formats: str):
    return pl.DataFrame({"t": [text]}).select(parse_date(pl.col("t"), list(formats))).item()


@pytest.mark.parametrize(
    ("text", "decimal", "expected"),
    [
        ("12 990,00", ",", "12990.00"),
        ("12\u00a0990,5", ",", "12990.50"),
        ("12.990", ",", "12990.00"),
        ("1.234.567,89 Ft", ",", "1234567.89"),
        ("-5 000,00", ",", "-5000.00"),
        ("0,10", ",", "0.10"),
        ("12,990.00", ".", "12990.00"),
        ("12990.5", ".", "12990.50"),
        ("\u2212200.00", ".", "-200.00"),
    ],
)
def test_money_is_read_exactly(text, decimal, expected):
    assert _money(text, decimal) == Decimal(expected)


@pytest.mark.parametrize(
    ("text", "decimal"),
    [("12990.00", ","), ("12990,00", "."), ("1 29 90", ","), ("n/a", ","), ("", ","),
     ("1,234", ","), ("99999999999999999999", ",")],
)
def test_doubtful_money_is_refused(text, decimal):
    assert _money(text, decimal) is None


def test_dates_follow_the_configured_format():
    assert _date("2026.11.05.", "%Y.%m.%d.") == dt.date(2026, 11, 5)
    assert _date("2026. 11. 5.", "%Y.%m.%d.") == dt.date(2026, 11, 5)
    assert _date("05/11/2026", "%d/%m/%Y") == dt.date(2026, 11, 5)
    assert _date("05/11/2026", "%m/%d/%Y") == dt.date(2026, 5, 11)
    assert _date("2026-11-05", "%Y.%m.%d.", "%Y-%m-%d") == dt.date(2026, 11, 5)


def test_impossible_dates_are_refused():
    assert _date("2026.11.31.", "%Y.%m.%d.") is None
    assert _date("26.11.05.", "%Y.%m.%d.") is None
    assert _date("25/12/2026", "%m/%d/%Y") is None


def _csv(tmp_path, text: str, encoding="windows-1250", **settings) -> Source:
    path = tmp_path / "file.csv"
    path.write_bytes(text.encode(encoding))
    return Source("orders", path, COLUMNS, ",", ["%Y.%m.%d."], **{"encoding": "windows-1250", "separator": ";"} | settings)


def test_windows_1250_and_row_numbers_with_a_blank_line(tmp_path):
    source = _csv(tmp_path, "Szám;Dátum;Vevő;Összeg;Pénznem\nA1;2026.11.01.;Őri Tünde;1 000,00;HUF\n\nA2;2026.11.02.;Űr;2,50;huf\n")
    rows = load_table(source, "HUF").rows
    assert rows["customer"].to_list() == ["Őri Tünde", "Űr"]
    assert rows["row"].to_list() == [2, 4]
    assert rows["amount"].to_list() == [Decimal("1000.00"), Decimal("2.50")]


def test_bad_rows_are_listed_and_not_dropped(tmp_path):
    source = _csv(tmp_path, "Szám;Dátum;Vevő;Összeg;Pénznem\nA1;2026.11.01.;x;1000.00;HUF\nA2;2026.13.01.;x;1;HUF\n"
                            "A3;2026.11.01.;x;1;EUR\nA4;2026.11.01.;x;1;HUF\nA4;2026.11.01.;x;1;HUF\n;2026.11.01.;x;1;HUF\n")
    table = load_table(source, "HUF")
    assert table.rows["number"].to_list() == ["A4"]
    assert table.rejected.rows() == [
        (2, "amount", "1000.00"), (3, "date", "2026.13.01."), (4, "currency", "EUR"), (6, "number", "A4"), (7, "number", ""),
    ]


def test_wrong_column_name_gives_a_helpful_message(tmp_path):
    source = _csv(tmp_path, "Szám;Dátum;Vevő;Ár;Pénznem\nA1;2026.11.01.;x;1;HUF\n")
    with pytest.raises(SetupError, match="column not found: Összeg(.|\n)*Ár"):
        load_table(source, "HUF")


def test_wrong_encoding_is_reported_and_not_shown_garbled(tmp_path):
    source = _csv(tmp_path, "Szám;Dátum;Vevő;Összeg;Pénznem\nA1;2026.11.01.;x;1;HUF\n", encoding="utf-8")
    with pytest.raises(SetupError):
        load_table(source, "HUF")


def test_excel_numbers_dates_and_typed_text(tmp_path):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(list(COLUMNS.values()))
    sheet.append(["B1", dt.datetime(2026, 11, 5), "x", 12990, "HUF"])
    sheet.append(["B2", "2026. 11. 06.", "x", "12 990,00", "HUF"])
    sheet.append(["B3", dt.date(2026, 11, 7), "x", 0.1 + 0.2, "HUF"])
    sheet.append(["B4", dt.date(2026, 11, 7), "x", 1.005, "HUF"])
    book.save(tmp_path / "file.xlsx")
    table = load_table(Source("invoices", tmp_path / "file.xlsx", COLUMNS, ",", ["%Y.%m.%d."]), "HUF")
    assert table.rows["amount"].to_list() == [Decimal("12990.00"), Decimal("12990.00"), Decimal("0.30")]
    assert table.rows["date"].to_list() == [dt.date(2026, 11, d) for d in (5, 6, 7)]
    assert table.rejected.rows() == [(5, "amount", "1,005")]  # a third decimal is not rounded away
