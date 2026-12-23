import codecs
import csv
import io
import re
import sys
from collections.abc import Iterator
from datetime import datetime
from decimal import MAX_PREC, Decimal, localcontext
from itertools import zip_longest
from typing import NoReturn


class InputError(Exception):
    """Input the program cannot read; the message is German and meant for the user."""


_COLUMNS = ("Datum", "Betrag", "Kategorie")

# German notation: dots only between groups of three digits, at most two decimals.
_AMOUNT = re.compile(r"-?([0-9]{1,3}(\.[0-9]{3})+|[0-9]+)(,[0-9]{1,2})?")
# Amounts with more significant digits are refused; 28 is Decimal's default precision.
_MAX_DIGITS = 28


def _amount(text: str) -> Decimal:
    text = text.strip()
    if not _AMOUNT.fullmatch(text):
        raise ValueError(text)
    amount = Decimal(text.replace(".", "").replace(",", "."))
    if len(amount.as_tuple().digits) > _MAX_DIGITS:
        raise ValueError(text)
    return amount


def _format(amount: Decimal) -> str:
    return f"{amount:,.2f}".translate(str.maketrans(",.", ".,"))


def _largest_first(item: tuple) -> tuple:
    name, amount = item
    return -amount, name.casefold()


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        # A byte order mark would otherwise end up in the first column name.
        return data.removeprefix(codecs.BOM_UTF8).decode("cp1252")
    except UnicodeDecodeError:
        raise InputError("Die Datei ist weder UTF-8 noch Windows-kodiert") from None


def _records(text: str) -> Iterator[tuple[int, list[str]]]:
    """The records with the physical line each one starts in."""
    # Strict rejects a quote that is never closed or has text behind the closing one.
    # A later quote at the end of a field still closes a stray one (valid CSV).
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=";", strict=True)
    start = 1
    try:
        for fields in reader:
            yield start, fields
            start = reader.line_num + 1
    except csv.Error:
        raise InputError(f"Zeile {start}: nicht lesbar") from None


def _check_columns(header: list[str], line: int) -> None:
    missing = [name for name in _COLUMNS if name.casefold() not in header]
    if missing:
        word, verb = ("Spalte", "fehlt") if len(missing) == 1 else ("Spalten", "fehlen")
        raise InputError(f"Zeile {line}: {word} {', '.join(missing)} {verb}")
    for name in _COLUMNS:
        if header.count(name.casefold()) > 1:
            raise InputError(f"Zeile {line}: Spalte {name} doppelt")


def report(
    data: bytes,
    year: int | None = None,
    total: bool = False,
    as_csv: bool = False,
    newest_first: bool = False,
) -> str:
    text = _decode(data)
    lines = ((number, fields) for number, fields in _records(text) if any(fields))
    line, names = next(lines, (1, []))
    header = [name.strip().casefold() for name in names]
    _check_columns(header, line)
    # Excel may pad the header with empty names; those are not columns.
    width = max(index for index, name in enumerate(header, 1) if name)
    # Amounts are bounded, their sums are not: add them without rounding.
    with localcontext(prec=MAX_PREC):
        months: dict[tuple[int, int], dict[str, tuple[str, Decimal]]] = {}
        spellings: dict[str, str] = {}
        overall: dict[str, tuple[str, Decimal]] = {}
        for number, fields in lines:
            if any(field.strip() for field in fields[width:]):
                raise InputError(f"Zeile {number}: zu viele Felder")
            row = dict(zip_longest(header, fields, fillvalue=""))
            try:
                date = datetime.strptime(row["datum"].strip(), "%d.%m.%Y")
            except ValueError:
                raise InputError(f"Zeile {number}: Datum ungültig") from None
            try:
                amount = _amount(row["betrag"])
            except ValueError:
                raise InputError(f"Zeile {number}: Betrag ungültig") from None
            name = row["kategorie"].strip()
            if not name:
                raise InputError(f"Zeile {number}: Kategorie fehlt")
            if len(name.splitlines()) > 1:
                raise InputError(f"Zeile {number}: Kategorie mit Zeilenumbruch")
            # The total block names a category as the file does first, in any year.
            spelling = spellings.setdefault(name.casefold(), name)
            # Only after all checks: a broken line of another year is still rejected.
            if year is not None and date.year != year:
                continue
            _add(months.setdefault((date.year, date.month), {}), name, amount)
            _add(overall, spelling, amount)
        ordered = sorted(months.items(), reverse=newest_first)
        if as_csv:
            return _csv(ordered)
        return _layout(ordered, overall if total else {})


def _add(sums: dict[str, tuple[str, Decimal]], name: str, amount: Decimal) -> None:
    """Categories match without regard to case; the first spelling added stays."""
    spelling, subtotal = sums.get(name.casefold(), (name, Decimal(0)))
    sums[name.casefold()] = spelling, subtotal + amount


def _month(year: int, month: int) -> str:
    return f"{month:02}.{year}"


def _rows(sums: dict[str, tuple[str, Decimal]]) -> list[tuple[str, str]]:
    """Name and formatted amount of each category, in the order of the output."""
    return [
        (name, _format(amount))
        for name, amount in sorted(sums.values(), key=_largest_first)
    ]


def _csv(months: list) -> str:
    """Call inside the unrounded decimal context: ordering negates amounts."""
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(("Monat", "Kategorie", "Betrag"))
    for (year, month), sums in months:
        writer.writerows((_month(year, month), *row) for row in _rows(sums))
    return output.getvalue()


def _layout(months: list, overall: dict) -> str:
    """Call inside the unrounded decimal context: it adds and negates amounts."""
    groups = [(_month(*when), sums) for when, sums in months]
    if overall:
        groups.append(("Gesamt", overall))
    blocks = []
    for heading, sums in groups:
        rows = _rows(sums)
        rows.append(
            ("Summe", _format(sum((total for _, total in sums.values()), Decimal(0))))
        )
        blocks.append((heading, rows))
    all_rows = [row for _, rows in blocks for row in rows]
    name_width = max((len(name) for name, _ in all_rows), default=0)
    amount_width = max((len(amount) for _, amount in all_rows), default=0)
    return "\n".join(
        heading
        + "\n"
        + "".join(
            f"  {name:<{name_width}}  {amount:>{amount_width}}\n"
            for name, amount in rows
        )
        for heading, rows in blocks
    )


_USAGE = (
    "Aufruf: python3 ausgaben.py DATEI [--jahr JJJJ] [--neueste] [--gesamt | --csv]"
)
# Not \d or int(): both take digits of other scripts, int() also signs and blanks.
_YEAR = re.compile(r"[0-9]{4}")


def _usage_error() -> NoReturn:
    print(_USAGE, file=sys.stderr)
    sys.exit(2)


def _arguments(arguments: list[str]) -> tuple[str, int | None, bool, bool, bool]:
    """Path, year, total, CSV and newest first; options before or after the path."""
    paths: list[str] = []
    years: list[str] = []
    total = False
    as_csv = False
    newest_first = False
    rest = iter(arguments)
    for argument in rest:
        if argument == "--jahr":
            years.append(next(rest, ""))
        elif argument == "--gesamt" and not total:
            total = True
        elif argument == "--csv" and not as_csv:
            as_csv = True
        elif argument == "--neueste" and not newest_first:
            newest_first = True
        elif argument.startswith("-"):
            _usage_error()
        else:
            paths.append(argument)
    if (
        len(paths) != 1
        or len(years) > 1
        or not all(map(_YEAR.fullmatch, years))
        or (total and as_csv)
    ):
        _usage_error()
    year = int(years[0]) if years else None
    return paths[0], year, total, as_csv, newest_first


def main() -> None:
    path, year, total, as_csv, newest_first = _arguments(sys.argv[1:])
    try:
        with open(path, "rb") as file:
            data = file.read()
        output = report(
            data, year, total=total, as_csv=as_csv, newest_first=newest_first
        )
    except OSError:
        sys.exit(f"Datei kann nicht gelesen werden: {path}")
    except InputError as error:
        sys.exit(str(error))
    sys.stdout.write(output)


if __name__ == "__main__":
    main()
