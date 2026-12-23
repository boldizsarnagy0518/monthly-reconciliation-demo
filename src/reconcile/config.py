"""Reads config.toml. Everything that depends on the shop's own exports is set there."""

import tomllib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


class SetupError(Exception):
    """A problem the user can fix: wrong file name, column name or setting."""


@dataclass(frozen=True)
class Source:
    kind: str  # "orders", "payouts" or "invoices"
    path: Path
    columns: dict[str, str]
    decimal: str
    date_formats: list[str]
    encoding: str = "utf-8"
    separator: str = ","
    sheet: str | None = None


@dataclass(frozen=True)
class Rules:
    currency: str
    order_prefix: str
    order_digits: int
    card_channel: str
    card_fee_percent: Decimal
    fee_tolerance: Decimal
    card_max_days: int
    bank_max_days: int


@dataclass(frozen=True)
class Config:
    shop_name: str
    month: str
    report_path: Path
    orders: Source
    payouts: Source
    invoices: Source
    rules: Rules


def load_config(path: Path) -> Config:
    """Paths inside the config file are relative to the config file itself."""
    if not path.exists():
        raise SetupError(f"Config file not found: {path}")
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.resolve().parent
    try:
        folder = base / raw["input_folder"]
        sources = {}
        for kind in ("orders", "payouts", "invoices"):
            section = dict(raw[kind])
            sources[kind] = Source(kind=kind, path=folder / section.pop("file"), **section)
        rules = dict(raw["rules"])
        for name in ("card_fee_percent", "fee_tolerance"):
            rules[name] = Decimal(str(rules[name]))
        return Config(raw["shop_name"], raw["month"], base / raw["report_file"], **sources, rules=Rules(**rules))
    except KeyError as error:
        raise SetupError(f"{path.name}: the setting {error} is missing") from error
    except TypeError as error:
        raise SetupError(f"{path.name}: a setting is missing or misspelled ({error})") from error
