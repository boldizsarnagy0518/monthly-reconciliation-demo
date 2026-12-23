"""Reads the config, runs the comparison and writes the report."""

import argparse
import sys
from pathlib import Path

from .config import Config, SetupError, load_config
from .load import Table, load_table
from .match import CHECK, OK, PROBLEM, ZERO, Result, reconcile
from .report import write_report


def compare(config: Config) -> tuple[dict[str, Table], Result]:
    tables = {s.kind: load_table(s, config.rules.currency) for s in (config.orders, config.payouts, config.invoices)}
    return tables, reconcile(tables["orders"], tables["payouts"], tables["invoices"], config.rules)


def run(config: Config) -> Result:
    tables, result = compare(config)
    path = write_report(config, tables, result)

    print("Rows read:      " + ", ".join(f"{kind} {table.rows.height}" for kind, table in tables.items()))
    skipped = sum(table.rejected.height for table in tables.values())
    if skipped:
        print(f"Rows skipped:   {skipped} (listed in the report)")
    count = {s: result.orders.filter(result.orders["status"] == s).height for s in (OK, PROBLEM, CHECK)}
    print(f"Orders:         {count[OK]} match, {count[PROBLEM]} do not match, {count[CHECK]} please check")
    payouts, invoices = unexplained(result)
    print(f"Totals:         unexplained difference {payouts} in payouts, {invoices} in invoices")
    print(f"Report:         {path}")
    if path != config.report_path:
        print(f"                {config.report_path.name} already exists and was not changed")
    return result


def unexplained(result: Result) -> tuple:
    """File total minus (order total + effect of every issue). Must be zero for payouts and invoices."""
    totals = result.totals
    base = totals["orders"] - totals["documented_refunds"]
    return (
        totals["payouts"] - base - sum((i.payout_diff for i in result.issues), ZERO),
        totals["invoices"] - base - sum((i.invoice_diff for i in result.issues), ZERO),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare orders, payouts and invoices; write one Excel report.")
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    try:
        run(load_config(parser.parse_args().config))
    except SetupError as error:
        sys.exit(f"Error: {error}")
