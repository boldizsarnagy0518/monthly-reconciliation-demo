# Monthly reconciliation demo

A fictional webshop compares three exports by hand every month: **orders**, **card and bank payouts**, and
**invoices**. This tool reads the three files and writes one Excel report that shows what matches, what does not, and
what a person must check.

It is a small demo for showing to business owners. All data is synthetic: the shop, the customers and the amounts are
invented.

![Summary page of the Excel report](docs/screenshot.png)

*The summary page, as printed by Excel. The report is in Hungarian because its readers are: Egyezik = matches,
Nem egyezik = does not match, Ellenőrizendő = please check.*

## Run it

You need [uv](https://docs.astral.sh/uv/). It installs the right Python version and the libraries.

```
uv run demo
```

This creates the three exports, compares them, writes `output/egyeztetes_2026-11.xlsx`, and then scores the result
against the list of planted errors.

| Command | What it does |
|---|---|
| `uv run demo` | Everything: data, comparison, report, score |
| `uv run reconcile` | Only the comparison, on the files that are already in `data/input` |
| `uv run pytest` | The tests |

An existing report is never overwritten. If the file is already there, the new one gets the date and time in its name,
and the command prints that name.

## What is in the report

1. **Összefoglaló** (summary): one page with the three groups, the issue types, and a check that the totals add up.
2. **Eltérések** (issues): sorted by amount, each with a reason, a next step, and links to the source rows.
3. **Minden rendelés** (all orders): one line per order with its status.
4. **Three copies of the source files.** Excel cannot link to a row inside a CSV file, so the links jump to a copy in
   which row N is row N of the original. Each copy also links to the original file.

A one-page explanation for owners, in Hungarian: [docs/tajekoztato.pdf](docs/tajekoztato.pdf).

## Matching rules

Payments and invoices are compared to orders with the same rules, in this order:

1. **Order number and amount are both right:** settled. Part payments count if they add up exactly.
2. **One document lists several order numbers and equals their sum:** settled.
3. **Anything left over** is compared to the orders that are still open. An order is suggested if at least two of these
   fit: the amount, the name, an order number that is one typing error away. The tool also tries sums of two to four
   open orders of the same customer. A suggestion always goes to "please check" with the reason. It is never booked.

What is still unexplained is a definite difference: missing, wrong amount, or duplicate. After that, the tool checks
late payouts, card fees, and refunds without a credit note.

Two safeguards:

- If a payment fits one order by number and another by name, amount and a one-digit typo, it goes to "please check".
- A cell that cannot be read exactly is not repaired. With a decimal comma configured, `12990.00` is refused, not read
  as 1 299 000. The row is listed in the report.

The rules are in [match.py](src/reconcile/match.py), and money is `Decimal` everywhere.

## Using other files

Edit [config.toml](config.toml). It sets the file names, column names, encoding, separator, decimal mark, date formats,
card fee and time limits. CSV and XLSX both work for each of the three files. The demo covers these styles:

| File | Style |
|---|---|
| Orders | CSV, Windows-1250, semicolons, `12 990,00`, `2026.11.05.` |
| Payouts | CSV, UTF-8, commas, `12,990.00`, `05/11/2026` (day first) |
| Invoices | XLSX with real numbers and dates, and some cells typed in as text |

## Test results

The demo month has 1,500 orders, 99 planted errors, and 37 harmless cases that only look like errors, such as a refund
with a proper credit note.

| Check | Result |
|---|---|
| Planted errors found | 99 of 99 |
| False alarms | 0 |
| Unexplained difference in the totals | 0.00 for payouts, 0.00 for invoices |

The 99 errors touch 103 orders (68 certain, 35 uncertain), because 8 of them cover two or three orders (+11), 4 are
payments without a known order (-4), and 3 orders have two errors each (-3).

An error counts as found only if the type, status, order numbers, amount and document all agree. The tests repeat this
on six other random months.

The planted error list is in `data/planted`, outside the input folder. The matching code never reads it: one test logs
every file that the comparison opens, and another checks that it does not import the demo package.

## Known weaknesses

- **The score is not a promise for real data.** The planted errors and the rules come from the same project, so they
  fit each other. Real exports will contain problems that nobody planted.
- **Month borders.** Each month is compared on its own. Money for last month's orders goes to "please check", and in
  real files there can be many of those.
- **Three files only.** Card and bank rows must be in one payout file.
- **Cancelled orders** are not recognised. They would show up as missing payments.
- **Refunds and credit notes** must be negative amounts. If their reference is mistyped, no order is suggested.
- **One currency, one order number format, one card fee percentage.** Rows in another currency are listed, not compared.
- **A payment by a different person is accepted** if the order number and the amount are exactly right and no other open
  order fits as well.
- **A skipped row has a side effect.** If a payout or invoice row cannot be read, its order is also reported as unpaid or
  not invoiced. Fix the skipped rows first, then run again.
- **Notes stay in the old report.** Every run writes a new file, and notes typed into an earlier one are not copied over.

## How it was built

AI coding agents wrote most of the code under my direction.

```
config.toml        column names, formats and rules
src/reconcile/     load.py, match.py, report.py, texts.py (all Hungarian texts), cli.py
src/demo/          synthetic data and scoring; never imported by src/reconcile
data/input/        the three exports
data/planted/      planted errors and harmless look-alikes
tests/
```
