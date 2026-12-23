"""Every Hungarian text in the report. Translate this file to get a report in another language."""

from datetime import date
from decimal import Decimal

from .match import CHECK, OK, PROBLEM, Issue

STATUS = {OK: "Egyezik", PROBLEM: "Nem egyezik", CHECK: "Ellenőrizendő"}

STATUS_MEANING = {
    OK: "A rendelés, a pénz és a számla összeér.",
    PROBLEM: "Biztos eltérés, teendő van vele.",
    CHECK: "A gép nem dönt helyette: embernek kell ránéznie.",
}

TYPES = {
    "missing_payment": "Hiányzó kifizetés",
    "wrong_payment": "Eltérő kifizetett összeg",
    "double_payment": "Kétszer fizetett rendelés",
    "late_payout": "Későn érkezett pénz",
    "fee_difference": "Eltérő kártyadíj",
    "refund_mismatch": "Rendezetlen visszatérítés",
    "missing_invoice": "Hiányzó számla",
    "duplicate_invoice": "Dupla számla",
    "wrong_invoice": "Eltérő számlaösszeg",
    "mistyped_reference": "Elírt vagy hiányzó hivatkozás",
    "combined_payment": "Több rendelés egy utalásban",
    "ambiguous": "Több rendelésre is illik",
    "unknown_order": "Ismeretlen rendelés",
    "unreadable_row": "Kihagyott sor",
}

SOURCE = {"orders": "Rendelés", "payouts": "Kifizetés", "invoices": "Számla"}
DOCUMENT = {"payments": "befizetés", "invoices": "számla", "refunds": "visszatérítés", "credit_notes": "helyesbítő számla"}
EVIDENCE = {
    "amount": "egyezik az összeg",
    "name": "egyezik a név",
    "number": "a rendelésszám egy elütésnyire van",
}

# (type, reason): (what is wrong, what to do)
_TEXTS = {
    ("missing_payment", "missing"): (
        "A rendeléshez nem érkezett pénz, és egyetlen azonosítatlan befizetés sem illik rá.",
        "Nézze meg, fizetett-e a vevő. Ha nem, küldjön emlékeztetőt.",
    ),
    ("missing_payment", "not_due"): (
        "Még nem érkezett rá pénz, de {due} napjáig időben van. A kifizetési fájl {last_payout} napjával véget ér.",
        "Nézze meg újra a következő kifizetési fájlban.",
    ),
    ("wrong_payment", "less"): (
        "A rendelés összege {expected}, de csak {got} érkezett. Hiányzik {difference}.",
        "Egyeztessen a vevővel a hiányzó összegről.",
    ),
    ("wrong_payment", "more"): (
        "A rendelés összege {expected}, de {got} érkezett. A többlet {difference}.",
        "Egyeztessen a vevővel a többletről.",
    ),
    ("double_payment", "same_amount"): (
        "Ugyanarra a rendelésre kétszer érkezett meg a teljes összeg: {first} és {document}.",
        "Ha valóban kétszer fizettek, utalja vissza a második összeget.",
    ),
    ("double_payment", "other_amount"): (
        "A rendelés már ki van fizetve ({first}), de érkezett rá még egy, eltérő összegű befizetés is ({document}).",
        "Derítse ki, mire vonatkozik a második befizetés.",
    ),
    ("late_payout", "late"): (
        "Az összeg rendben van, de a pénz {days} nappal a rendelés után érkezett meg. A beállított határ {limit} nap.",
        "Ha többször előfordul, kérdezzen rá a szolgáltatónál vagy a vevőnél.",
    ),
    ("fee_difference", "more"): (
        "A beállított {percent}%-os díj {expected} lenne, de {got} díjat vontak le. A többlet {difference}.",
        "Kérdezzen rá a kártyás szolgáltatónál.",
    ),
    ("fee_difference", "less"): (
        "A beállított {percent}%-os díj {expected} lenne, de csak {got} díjat vontak le. A különbség {difference}.",
        "Ellenőrizze, hogy a beállított díj még érvényes-e.",
    ),
    ("fee_difference", "row_does_not_add_up"): (
        "A sor önmagában sem jön ki: {gross} bruttó, {fee} díj, mégis {net} nettó szerepel benne.",
        "Kérjen javított kimutatást a szolgáltatótól.",
    ),
    ("refund_mismatch", "no_credit_note"): (
        "A vevő visszakapott {refunded} összeget, de helyesbítő számla nem található róla.",
        "Készüljön helyesbítő számla a visszatérítésről.",
    ),
    ("refund_mismatch", "no_refund"): (
        "Helyesbítő számla készült {credited} összegről, de a visszautalás nem található.",
        "Nézze meg, elindult-e a visszautalás.",
    ),
    ("refund_mismatch", "amounts_differ"): (
        "A vevő {refunded} összeget kapott vissza, a helyesbítő számlán viszont {credited} szerepel.",
        "Derítse ki, melyik összeg a helyes.",
    ),
    ("missing_invoice", "missing"): (
        "A rendeléshez nem található számla.",
        "Állítsa ki a számlát, vagy keresse meg, milyen hivatkozással készült el.",
    ),
    ("duplicate_invoice", "same_amount"): (
        "Ugyanarról a rendelésről két azonos összegű számla készült: {first} és {document}.",
        "Döntse el, melyik az érvényes. A másikat érvényteleníteni kell.",
    ),
    ("duplicate_invoice", "other_amount"): (
        "A rendelésről van helyes összegű számla ({first}), de készült egy eltérő összegű is ({document}).",
        "Derítse ki, mire vonatkozik a második számla.",
    ),
    ("wrong_invoice", "less"): (
        "A rendelés összege {expected}, a számlán viszont csak {got} szerepel. A különbség {difference}.",
        "Derítse ki, melyik összeg a helyes. Ha a számla hibás, helyesbíteni kell.",
    ),
    ("wrong_invoice", "more"): (
        "A rendelés összege {expected}, a számlán viszont {got} szerepel. A különbség {difference}.",
        "Derítse ki, melyik összeg a helyes. Ha a számla hibás, helyesbíteni kell.",
    ),
    ("mistyped_reference", "mistyped"): (
        "A hivatkozás „{reference}”, de a {kind} inkább ehhez tartozhat: {orders}. Miért? {evidence}.",
        "Hasonlítsa össze a két sort, és döntse el, összetartoznak-e.",
    ),
    ("mistyped_reference", "no_reference"): (
        "A hivatkozásban („{reference}”) nincs rendelésszám. A {kind} ehhez tartozhat: {orders}. Miért? {evidence}.",
        "Hasonlítsa össze a két sort, és döntse el, összetartoznak-e.",
    ),
    ("ambiguous", "several_orders"): (
        "A {kind} ({amount}) egyformán illik ezekre: {orders}. Legfeljebb az egyikhez tartozhat, a többi nyitva marad.",
        "Kérdezze meg a vevőt, melyik rendelésre gondolt.",
    ),
    ("ambiguous", "several_sums"): (
        "A {kind} ({amount}) többféle módon is kijön ugyanannak a vevőnek a rendeléseiből. Szóba jöhet: {orders}.",
        "Kérdezze meg a vevőt, melyik rendelésekre gondolt.",
    ),
    ("combined_payment", "sum_fits"): (
        "Az összeg ({amount}) pontosan kiadja ugyanannak a vevőnek {count} rendelését: {orders}. "
        "A hivatkozás („{reference}”) viszont nem sorolja fel mindet.",
        "Erősítse meg, hogy az összeg mindegyik rendelést fedezi.",
    ),
    ("combined_payment", "list_differs"): (
        "A hivatkozás több rendelést sorol fel ({orders}). Ezek összege {expected}, de {got} szerepel a tételen.",
        "Egyeztessen a vevővel, melyik rendelésre mennyi jut.",
    ),
    ("combined_payment", "list_overlaps"): (
        "A hivatkozás több rendelést sorol fel ({orders}), de ezek közül legalább egy már rendezve van.",
        "Derítse ki, melyik tétel melyik rendeléshez tartozik.",
    ),
    ("unknown_order", "not_in_export"): (
        "A {kind} hivatkozása („{reference}”) nem köthető egyetlen havi rendeléshez sem.",
        "Keresse meg a rendelést a korábbi hónapokban.",
    ),
    ("unknown_order", "no_order_found"): (
        "A hivatkozásban („{reference}”) nincs felismerhető rendelésszám, és a {kind} egyetlen nyitott rendelésre sem illik.",
        "Azonosítsa a befizetőt vagy a rendelést a saját nyilvántartásából.",
    ),
    ("unreadable_row", "unreadable"): (
        "A(z) „{column}” oszlop értéke nem olvasható biztosan: „{value}”. A sor kimaradt az egyeztetésből.",
        "Javítsa a cellát a forrásfájlban, majd futtassa újra.",
    ),
    ("unreadable_row", "other_currency"): (
        "A sor pénzneme „{value}”, nem a beállított pénznem. A sor kimaradt az egyeztetésből.",
        "Egyeztesse ezt a tételt kézzel.",
    ),
    ("unreadable_row", "repeated_number"): (
        "Ez az azonosító már szerepelt a fájlban: „{value}”. A sor kimaradt az egyeztetésből.",
        "Nézze meg, hogy a sor véletlenül került-e be kétszer.",
    ),
}


def money(amount: Decimal) -> str:
    """12990 -> '12 990 Ft', 369.2 -> '369,20 Ft' (with non-breaking spaces)."""
    digits = f"{amount:,.0f}" if amount == amount.to_integral_value() else f"{amount:,.2f}"
    return digits.replace(",", "\u00a0").replace(".", ",") + "\u00a0Ft"


def explain(issue: Issue) -> tuple[str, str]:
    """What is wrong, and what to do about it."""
    values = {"amount": money(issue.amount), "difference": money(issue.amount), "orders": ", ".join(issue.orders),
              "count": len(issue.orders)}
    for name, value in issue.facts.items():
        if name == "percent":
            value = f"{value}".replace(".", ",")
        elif name == "kind":
            value = DOCUMENT[value]
        elif name == "evidence":
            value = ", ".join(EVIDENCE[e] for e in value).capitalize()
        elif isinstance(value, Decimal):
            value = money(value)
        elif isinstance(value, date):
            value = f"{value:%Y.%m.%d.}"
        values[name] = value
    what, todo = _TEXTS[issue.type, issue.reason]
    return what.format(**values), todo
