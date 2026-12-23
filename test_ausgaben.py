import csv
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ausgaben import InputError, report

HEADER = "Datum;Betrag;Kategorie"


def csv_bytes(*rows, header=HEADER, encoding="utf-8"):
    return "".join(line + "\r\n" for line in (header, *rows)).encode(encoding)


def words(output):
    """The output as words per line, so that only the layout test depends on spacing."""
    return [line.split() for line in output.splitlines()]


class ReportTest(unittest.TestCase):
    def assert_rejected(self, data, message):
        with self.assertRaises(InputError) as raised:
            report(data)
        self.assertEqual(str(raised.exception), message)

    def test_one_entry_gives_a_month_block(self):
        output = report(csv_bytes("31.12.2026;12,50;Essen"))

        self.assertEqual(output, "12.2026\n  Essen  12,50\n  Summe  12,50\n")

    def test_months_run_from_oldest_to_newest_across_years(self):
        output = report(
            csv_bytes(
                "05.01.2026;1,00;Essen",
                "31.12.2025;2,00;Essen",
                "01.02.2026;3,00;Essen",
            )
        )

        headings = [line for line in output.splitlines() if line[:1].isdigit()]
        self.assertEqual(headings, ["12.2025", "01.2026", "02.2026"])

    def test_each_month_ends_with_the_sum_of_its_categories(self):
        output = report(
            csv_bytes(
                "01.01.2026;10,10;Essen",
                "02.01.2026;0,20;Miete",
                "03.01.2026;5,00;Essen",
                "01.02.2026;7,00;Essen",
            )
        )

        self.assertEqual(
            words(output),
            [
                ["01.2026"],
                ["Essen", "15,10"],
                ["Miete", "0,20"],
                ["Summe", "15,30"],
                [],
                ["02.2026"],
                ["Essen", "7,00"],
                ["Summe", "7,00"],
            ],
        )

    def test_categories_run_by_sum_and_equal_sums_by_name(self):
        output = report(
            csv_bytes(
                "01.01.2026;1,00;Kino",
                "02.01.2026;5,00;Obst",
                "03.01.2026;5,00;bahn",
                "04.01.2026;9,00;Miete",
            )
        )

        names = [line[0] for line in words(output)[1:-1]]
        self.assertEqual(names, ["Miete", "bahn", "Obst", "Kino"])

    def test_a_negative_amount_lowers_the_sum_of_its_category(self):
        output = report(
            csv_bytes(
                "01.01.2026;50,00;Kleidung",
                "02.01.2026;-20,00;Kleidung",
            )
        )

        self.assertEqual(words(output)[1:], [["Kleidung", "30,00"], ["Summe", "30,00"]])

    def test_case_and_surrounding_blanks_do_not_split_a_category(self):
        output = report(
            csv_bytes(
                "01.01.2026;1,00; Essen ",
                "02.01.2026;2,00;essen ",
                "03.01.2026;4,00;  ESSEN",
            )
        )

        self.assertEqual(output, "01.2026\n  Essen  7,00\n  Summe  7,00\n")

    def test_columns_are_found_by_name_in_any_order_and_others_ignored(self):
        output = report(
            csv_bytes(
                "Essen;Bäcker;4,50;31.12.2026",
                header=" kategorie ;Notiz;BETRAG; datum",
            )
        )

        self.assertEqual(
            words(output), [["12.2026"], ["Essen", "4,50"], ["Summe", "4,50"]]
        )

    def test_utf8_with_bom_and_cp1252_give_the_same_output(self):
        entry = "31.12.2026;4,50;Bücher – 5€"
        utf8 = report(csv_bytes(entry, encoding="utf-8-sig"))
        cp1252 = report(csv_bytes(entry, encoding="cp1252"))

        self.assertEqual(utf8, cp1252)
        self.assertEqual(words(utf8)[1], ["Bücher", "–", "5€", "4,50"])

    def test_amounts_are_read_and_printed_with_a_thousands_separator(self):
        output = report(csv_bytes("01.01.2026;1.234,56;Miete"))

        self.assertEqual(
            words(output)[1:], [["Miete", "1.234,56"], ["Summe", "1.234,56"]]
        )

    def test_empty_lines_and_lines_of_semicolons_change_nothing(self):
        entry = "01.01.2026;1,00;Essen"

        self.assertEqual(
            report(csv_bytes("", entry, ";;", "")),
            report(csv_bytes(entry)),
        )

    def test_empty_lines_before_the_header_change_nothing(self):
        entry = "01.01.2026;1,00;Essen"

        self.assertEqual(
            report(csv_bytes(HEADER, entry, header=";;\r\n")),
            report(csv_bytes(entry)),
        )

    def test_a_category_with_only_refunds_comes_last(self):
        output = report(
            csv_bytes(
                "01.01.2026;-20,00;Retoure",
                "02.01.2026;10,00;Essen",
                "03.01.2026;5,00;Kino",
            )
        )

        self.assertEqual(
            words(output)[1:],
            [
                ["Essen", "10,00"],
                ["Kino", "5,00"],
                ["Retoure", "-20,00"],
                ["Summe", "-5,00"],
            ],
        )

    def test_a_quoted_field_may_hold_a_semicolon(self):
        output = report(
            csv_bytes(
                '01.01.2026;"Brot; Milch";3,00;Essen',
                header="Datum;Notiz;Betrag;Kategorie",
            )
        )

        self.assertEqual(words(output)[1:], [["Essen", "3,00"], ["Summe", "3,00"]])

    def test_sums_are_exact_so_that_equal_sums_are_ordered_by_name(self):
        output = report(
            csv_bytes(
                "01.01.2026;0,30;Bahn",
                "02.01.2026;0,10;Obst",
                "03.01.2026;0,20;Obst",
            )
        )

        self.assertEqual([line[0] for line in words(output)[1:-1]], ["Bahn", "Obst"])

    def test_a_file_without_entries_gives_no_output(self):
        self.assertEqual(report(csv_bytes()), "")

    def test_names_and_amounts_line_up_across_months(self):
        output = report(
            csv_bytes(
                "01.01.2026;1.200,00;Miete",
                "02.01.2026;3,50;Haushaltswaren",
                "01.02.2026;7,00;Kino",
            )
        )

        self.assertEqual(
            output,
            (
                "01.2026\n"
                "  Miete           1.200,00\n"
                "  Haushaltswaren      3,50\n"
                "  Summe           1.203,50\n"
                "\n"
                "02.2026\n"
                "  Kino                7,00\n"
                "  Summe               7,00\n"
            ),
        )

    def test_a_non_numeric_amount_names_the_line(self):
        data = csv_bytes("01.01.2026;1,00;Essen", "02.01.2026;zwölf;Essen")

        self.assert_rejected(data, "Zeile 3: Betrag ungültig")

    def test_an_invalid_date_names_the_line(self):
        for date in ("31.02.2026", "2026-12-31", ""):
            with self.subTest(date=date):
                self.assert_rejected(
                    csv_bytes("01.01.2026;1,00;Essen", f"{date};1,00;Essen"),
                    "Zeile 3: Datum ungültig",
                )

    def test_blanks_around_a_date_are_ignored(self):
        self.assertEqual(
            report(csv_bytes(" 31.12.2026 ;1,00;Essen")),
            report(csv_bytes("31.12.2026;1,00;Essen")),
        )

    def test_an_empty_category_names_the_line(self):
        for line in ("01.01.2026;1,00;", "01.01.2026;1,00;  ", "01.01.2026;1,00"):
            with self.subTest(line=line):
                self.assert_rejected(
                    csv_bytes("01.01.2026;1,00;Essen", line), "Zeile 3: Kategorie fehlt"
                )

    def test_a_line_that_lacks_its_last_fields_names_the_line(self):
        self.assert_rejected(csv_bytes("01.01.2026"), "Zeile 2: Betrag ungültig")

    def assert_amount_rejected(self, *amounts):
        for amount in amounts:
            with self.subTest(amount=amount):
                self.assert_rejected(
                    csv_bytes(f"01.01.2026;{amount};Essen"), "Zeile 2: Betrag ungültig"
                )

    def test_an_amount_with_a_decimal_point_is_rejected(self):
        self.assert_amount_rejected("12.50", "-12.50")

    def test_an_amount_outside_the_german_notation_is_rejected(self):
        self.assert_amount_rejected(
            "1234.567", "1.23,45", ".5", "1_000", "1e3", "NaN", "Infinity"
        )

    def test_an_amount_with_more_than_two_decimals_is_rejected(self):
        self.assert_amount_rejected("12,500", "-0,001", "1.234,567")

    def test_an_amount_with_a_currency_sign_is_rejected(self):
        self.assert_amount_rejected(
            "12,50 €", "12,50€", "€12,50", "$12,50", "12,50 EUR"
        )

    def test_german_amounts_of_every_shape_are_read(self):
        output = report(
            csv_bytes(
                "01.01.2026; 1234,5 ;A",
                "01.01.2026; -1.000.000 ;B",
                "01.01.2026;7;C",
            )
        )

        self.assertEqual(
            [line[:2] for line in words(output)[1:-1]],
            [["A", "1.234,50"], ["C", "7,00"], ["B", "-1.000.000,00"]],
        )

    def test_a_missing_column_is_named_in_line_1(self):
        for header, column in (
            ("Tag;Betrag;Kategorie", "Datum"),
            ("Datum;Summe;Kategorie", "Betrag"),
            ("Datum;Betrag", "Kategorie"),
        ):
            with self.subTest(column=column):
                self.assert_rejected(
                    csv_bytes(header=header), f"Zeile 1: Spalte {column} fehlt"
                )

    def test_a_duplicate_column_is_named_in_line_1(self):
        for header, column in (
            ("Datum;Betrag;Kategorie; datum ", "Datum"),
            ("Datum;Betrag;BETRAG;Kategorie", "Betrag"),
            ("kategorie;Datum;Betrag;Kategorie", "Kategorie"),
        ):
            with self.subTest(column=column):
                self.assert_rejected(
                    csv_bytes(header=header), f"Zeile 1: Spalte {column} doppelt"
                )

    def test_a_further_column_may_occur_twice(self):
        output = report(
            csv_bytes(
                "01.01.2026;1,00;Essen;a;b",
                header="Datum;Betrag;Kategorie;Notiz;Notiz",
            )
        )

        self.assertEqual(words(output)[1:], [["Essen", "1,00"], ["Summe", "1,00"]])

    def test_a_file_without_a_header_line_misses_all_columns_in_line_1(self):
        for data in (b"", b"\xef\xbb\xbf", b"\r\n\r\n", b";;\r\n;;\r\n"):
            with self.subTest(data=data):
                self.assert_rejected(
                    data, "Zeile 1: Spalten Datum, Betrag, Kategorie fehlen"
                )

    def test_line_numbers_count_empty_lines_before_the_header(self):
        self.assert_rejected(
            csv_bytes(HEADER, "", "01.01.2026;zwölf;Essen", header=";;\r\n"),
            "Zeile 5: Betrag ungültig",
        )

    def test_a_missing_column_names_the_physical_line_of_the_header(self):
        self.assert_rejected(
            csv_bytes("Datum;Betrag", header=";;\r\n"),
            "Zeile 3: Spalte Kategorie fehlt",
        )

    def test_a_record_over_several_lines_names_its_first_line(self):
        data = csv_bytes(
            '01.01.2026;zwölf;Essen;"eins\r\nzwei"',
            header="Datum;Betrag;Kategorie;Notiz",
        )

        self.assert_rejected(data, "Zeile 2: Betrag ungültig")

    def test_line_numbers_go_on_after_a_record_over_several_lines(self):
        data = csv_bytes(
            '01.01.2026;1,00;Essen;"eins\r\nzwei"',
            "02.01.2026;zwölf;Essen;",
            header="Datum;Betrag;Kategorie;Notiz",
        )

        self.assert_rejected(data, "Zeile 4: Betrag ungültig")

    def test_a_cp1252_line_after_a_utf8_bom_does_not_hide_the_header(self):
        data = b"\xef\xbb\xbf" + csv_bytes("01.01.2026;1,00;Büro", encoding="cp1252")

        self.assertEqual(words(report(data))[1], ["Büro", "1,00"])

    def test_bytes_that_neither_encoding_decodes_are_rejected(self):
        data = csv_bytes("01.01.2026;1,00;Essen") + b"\x81\r\n"

        self.assert_rejected(data, "Die Datei ist weder UTF-8 noch Windows-kodiert")

    def test_a_line_the_csv_reader_gives_up_on_is_named(self):
        data = csv_bytes("01.01.2026;1,00;Essen", '02.01.2026;1,00;"' + "x" * 200_000)

        self.assert_rejected(data, "Zeile 3: nicht lesbar")

    def test_a_stray_quote_names_its_line_instead_of_swallowing_the_rest(self):
        for name, rest in (
            ("never closed", "03.01.2026;3,00;Essen;"),
            ("closed by a later stray quote", '03.01.2026;3,00;Essen;"Cola'),
        ):
            with self.subTest(name):
                data = csv_bytes(
                    "01.01.2026;1,00;Essen;",
                    '02.01.2026;2,00;Essen;"Pizza',
                    rest,
                    header="Datum;Betrag;Kategorie;Notiz",
                )

                self.assert_rejected(data, "Zeile 3: nicht lesbar")

    def test_a_doubled_quote_in_a_quoted_field_is_read_as_one_quote(self):
        output = report(csv_bytes('01.01.2026;1,00;"a""b"'))

        self.assertEqual(words(output)[1], ['a"b', "1,00"])

    def test_surplus_fields_name_the_line(self):
        for line in (
            "01.01.2026;12;50;Essen",
            "01.01.2026;12;50;Essen;;",
            "01.01.2026;1,00;Essen;;x",
        ):
            with self.subTest(line=line):
                self.assert_rejected(
                    csv_bytes("01.01.2026;1,00;Essen", line), "Zeile 3: zu viele Felder"
                )

    def test_trailing_empty_fields_change_nothing(self):
        entry = "01.01.2026;1,00;Essen"

        self.assertEqual(
            report(csv_bytes(entry + ";; ;")),
            report(csv_bytes(entry)),
        )

    def test_empty_names_at_the_end_of_the_header_do_not_allow_surplus_fields(self):
        self.assert_rejected(
            csv_bytes("01.01.2026;12;50;Essen", header=HEADER + ";; "),
            "Zeile 2: zu viele Felder",
        )

    def test_a_column_without_a_name_before_a_named_one_still_counts(self):
        data = csv_bytes("01.01.2026;x;1,00;Essen", header="Datum;;Betrag;Kategorie")

        self.assertEqual(words(report(data))[1], ["Essen", "1,00"])

    def test_an_amount_with_more_than_28_significant_digits_is_rejected(self):
        self.assert_amount_rejected("1" * 29, "-" + "1" * 27 + ",25")

    def test_an_amount_with_28_significant_digits_is_read_exactly(self):
        output = report(csv_bytes("01.01.2026;00" + "1" * 26 + ",25;Essen"))

        self.assertEqual(words(output)[1][1], "11" + ".111" * 8 + ",25")

    def test_sums_of_the_longest_amounts_are_not_rounded(self):
        longest = "9" * 28
        output = report(
            csv_bytes(
                f"01.01.2026;{longest};A",
                f"01.01.2026;{longest};A",
                "01.01.2026;0,25;A",
                "01.01.2026;0,50;B",
            )
        )

        total = "19" + ".999" * 8 + ".998"
        self.assertEqual(
            [line[1] for line in words(output)[1:]],
            [total + ",25", "0,50", total + ",75"],
        )

    def test_a_category_holding_a_line_break_names_the_line(self):
        for category in ("Es\r\nsen", "Es\nsen", "Es\rsen", "Es\u2028sen"):
            with self.subTest(category=category):
                self.assert_rejected(
                    csv_bytes("01.01.2026;1,00;Essen", f'01.01.2026;1,00;"{category}"'),
                    "Zeile 3: Kategorie mit Zeilenumbruch",
                )

    def test_line_breaks_around_a_category_are_ignored_like_blanks(self):
        self.assertEqual(
            report(csv_bytes('01.01.2026;1,00;"\r\nEssen\r\n"')),
            report(csv_bytes("01.01.2026;1,00;Essen")),
        )

    def test_with_a_year_only_the_months_of_that_year_are_printed(self):
        output = report(
            csv_bytes(
                "31.12.2025;1.000,00;Haushaltswaren",
                "01.01.2026;1,00;Essen",
                "31.12.2026;2,00;Essen",
                "01.01.2027;3,00;Essen",
            ),
            year=2026,
        )

        self.assertEqual(
            output,
            (
                "01.2026\n  Essen  1,00\n  Summe  1,00\n"
                "\n"
                "12.2026\n  Essen  2,00\n  Summe  2,00\n"
            ),
        )

    def test_a_year_without_entries_gives_an_empty_output(self):
        data = csv_bytes("31.12.2025;1,00;Essen", "01.01.2027;2,00;Essen")

        self.assertEqual(report(data, year=2026), "")

    def test_a_broken_line_of_another_year_is_still_rejected(self):
        for line, message in (
            ("01.01.2025;zwölf;Essen", "Zeile 3: Betrag ungültig"),
            ("01.01.2025;1,00;", "Zeile 3: Kategorie fehlt"),
            ('01.01.2025;1,00;"Es\nsen"', "Zeile 3: Kategorie mit Zeilenumbruch"),
        ):
            with self.subTest(line=line):
                data = csv_bytes("01.01.2026;1,00;Essen", line)

                with self.assertRaises(InputError) as raised:
                    report(data, year=2026)

                self.assertEqual(str(raised.exception), message)

    def test_with_total_a_block_of_sums_over_all_months_comes_last(self):
        output = report(
            csv_bytes(
                "01.12.2025;10,00;Essen",
                "01.01.2026;0,20;Miete",
                "02.01.2026;5,00;Essen",
            ),
            total=True,
        )

        self.assertEqual(
            words(output)[-5:],
            [[], ["Gesamt"], ["Essen", "15,00"], ["Miete", "0,20"], ["Summe", "15,20"]],
        )

    def test_the_total_block_takes_the_spelling_that_comes_first_in_the_file(self):
        # The first line of the category in the file has the later date.
        data = csv_bytes(
            "01.02.2026;4,00;Essen",
            "01.01.2026;2,00;essen",
        )

        self.assertEqual(words(report(data, total=True))[-2], ["Essen", "6,00"])
        # The year of the first spelling is not printed, the file still names it first.
        data = csv_bytes("01.01.2025;1,00;essen", "01.01.2026;2,00;Essen")

        self.assertEqual(
            words(report(data, year=2026, total=True))[-2], ["essen", "2,00"]
        )

    def test_with_total_and_a_year_the_block_adds_up_that_year_alone(self):
        data = csv_bytes(
            "31.12.2025;100,00;Essen",
            "01.01.2026;1,00;Essen",
            "01.02.2026;2,00;Essen",
            "01.01.2027;200,00;Miete",
        )

        output = report(data, year=2026, total=True)

        self.assertEqual(
            words(output)[-4:],
            [[], ["Gesamt"], ["Essen", "3,00"], ["Summe", "3,00"]],
        )

    def test_the_total_block_runs_by_sum_and_equal_sums_by_name(self):
        # No month holds the categories in the order of their sums over both.
        output = report(
            csv_bytes(
                "01.01.2026;4,00;Kino",
                "01.01.2026;3,00;Obst",
                "01.02.2026;3,00;Obst",
                "01.02.2026;6,00;bahn",
            ),
            total=True,
        )

        names = [line[0] for line in words(output)[-4:-1]]
        self.assertEqual(names, ["bahn", "Obst", "Kino"])

    def test_a_name_only_the_total_block_holds_widens_every_block(self):
        data = csv_bytes("01.01.2025;1,00;STRASSE", "01.01.2026;1,00;Straße")

        self.assertEqual(
            report(data, year=2026, total=True),
            (
                "01.2026\n"
                "  Straße   1,00\n"
                "  Summe    1,00\n"
                "\n"
                "Gesamt\n"
                "  STRASSE  1,00\n"
                "  Summe    1,00\n"
            ),
        )

    def test_names_and_amounts_line_up_with_the_total_block(self):
        # The widest amounts stand in the total block alone.
        output = report(
            csv_bytes("01.01.2026;600,00;Miete", "01.02.2026;600,00;Miete"),
            total=True,
        )

        self.assertEqual(
            output,
            (
                "01.2026\n"
                "  Miete    600,00\n"
                "  Summe    600,00\n"
                "\n"
                "02.2026\n"
                "  Miete    600,00\n"
                "  Summe    600,00\n"
                "\n"
                "Gesamt\n"
                "  Miete  1.200,00\n"
                "  Summe  1.200,00\n"
            ),
        )

    def test_with_total_no_entries_give_an_empty_output(self):
        self.assertEqual(report(csv_bytes(), total=True), "")
        data = csv_bytes("31.12.2025;1,00;Essen")
        self.assertEqual(report(data, year=2026, total=True), "")

    def test_as_csv_writes_a_line_per_category_and_month_in_report_order(self):
        output = report(
            csv_bytes(
                "01.02.2026;5,00;Kino",
                "02.01.2026;3,00;Obst",
                "03.01.2026;1.200,00;Miete",
                "04.01.2026;-6,00;Bahn",
                "05.01.2026;1,00;obst",
                "06.01.2026;4,00;Auto",
                "07.12.2025;7,00;Kino",
            ),
            as_csv=True,
        )

        self.assertEqual(
            output,
            "Monat;Kategorie;Betrag\n"
            "12.2025;Kino;7,00\n"
            "01.2026;Miete;1.200,00\n"
            "01.2026;Auto;4,00\n"
            "01.2026;Obst;4,00\n"
            "01.2026;Bahn;-6,00\n"
            "02.2026;Kino;5,00\n",
        )

    def test_as_csv_orders_sums_that_differ_in_the_last_of_many_digits(self):
        # Rounded to the default 28 digits they tie, and the name would decide.
        big = "99999999999999999999999999,99"
        output = report(
            csv_bytes(
                f"01.01.2026;{big};a",
                f"01.01.2026;{big};a",
                f"01.01.2026;{big};b",
                f"01.01.2026;{big};b",
                "01.01.2026;0,01;b",
            ),
            as_csv=True,
        )

        self.assertEqual(
            [line.split(";")[1] for line in output.splitlines()[1:]], ["b", "a"]
        )

    def test_as_csv_quotes_a_category_so_that_a_reader_gives_it_back(self):
        # A quote inside an unquoted field reads back anyway, one at its start not.
        output = report(
            csv_bytes(
                '01.01.2026;2,00;"Brot; Milch"',
                '01.01.2026;1,00;"""Bio"" Laden"',
            ),
            as_csv=True,
        )

        rows = list(csv.reader(io.StringIO(output, newline=""), delimiter=";"))
        self.assertEqual(
            rows[1:],
            [["01.2026", "Brot; Milch", "2,00"], ["01.2026", '"Bio" Laden', "1,00"]],
        )

    def test_as_csv_with_a_year_writes_the_lines_of_that_year_alone(self):
        data = csv_bytes(
            "31.12.2025;1,00;Essen",
            "01.01.2026;2,00;Essen",
            "01.01.2027;3,00;Essen",
        )

        self.assertEqual(
            report(data, year=2026, as_csv=True),
            "Monat;Kategorie;Betrag\n01.2026;Essen;2,00\n",
        )

    def test_as_csv_without_entries_gives_the_header_alone(self):
        header = "Monat;Kategorie;Betrag\n"
        self.assertEqual(report(csv_bytes(), as_csv=True), header)
        data = csv_bytes("31.12.2025;1,00;Essen")
        self.assertEqual(report(data, year=2026, as_csv=True), header)

    def test_newest_first_turns_the_months_around_but_not_their_categories(self):
        # As text "12.2025" sorts behind both months of 2026.
        output = report(
            csv_bytes(
                "05.01.2026;9,00;Obst",
                "06.01.2026;1,00;Miete",
                "31.12.2025;2,00;Essen",
                "01.02.2026;8,00;Kino",
                "02.02.2026;3,00;Bahn",
            ),
            newest_first=True,
        )

        self.assertEqual(
            [line[0] for line in words(output) if line],
            ["02.2026", "Kino", "Bahn", "Summe"]
            + ["01.2026", "Obst", "Miete", "Summe"]
            + ["12.2025", "Essen", "Summe"],
        )

    def test_newest_first_with_total_keeps_the_total_block_last(self):
        output = report(
            csv_bytes("01.12.2025;1,00;Essen", "01.01.2026;2,00;Essen"),
            total=True,
            newest_first=True,
        )

        headings = [line for line in output.splitlines() if line[:1] != " " and line]
        self.assertEqual(headings, ["01.2026", "12.2025", "Gesamt"])

    def test_as_csv_newest_first_runs_the_lines_in_the_same_order_of_months(self):
        output = report(
            csv_bytes(
                "05.01.2026;1,00;Obst",
                "06.01.2026;9,00;Miete",
                "31.12.2025;2,00;Essen",
                "01.02.2026;3,00;Kino",
            ),
            as_csv=True,
            newest_first=True,
        )

        self.assertEqual(
            output,
            "Monat;Kategorie;Betrag\n"
            "02.2026;Kino;3,00\n"
            "01.2026;Miete;9,00\n"
            "01.2026;Obst;1,00\n"
            "12.2025;Essen;2,00\n",
        )


def run_program(*arguments):
    return subprocess.run(
        [sys.executable, Path(__file__).with_name("ausgaben.py"), *arguments],
        capture_output=True,
        check=False,
        encoding="utf-8",
        timeout=60,
    )


USAGE = (
    "Aufruf: python3 ausgaben.py DATEI [--jahr JJJJ] [--neueste] [--gesamt | --csv]\n"
)


class CommandLineTest(unittest.TestCase):
    def test_a_valid_file_prints_the_report_and_exits_0(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("31.12.2026;12,50;Essen"))

            run = run_program(path)

        self.assertEqual(run.stdout, "12.2026\n  Essen  12,50\n  Summe  12,50\n")
        self.assertEqual(run.stderr, "")
        self.assertEqual(run.returncode, 0)

    def test_a_broken_file_prints_one_message_only_and_exits_1(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(
                csv_bytes("01.01.2026;1,00;Essen", "02.01.2026;zwölf;Essen")
            )

            run = run_program(path)

        self.assertEqual(run.stderr, "Zeile 3: Betrag ungültig\n")
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.returncode, 1)

    def test_a_file_that_does_not_exist_is_named_and_exits_1(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "fehlt.csv")

            run = run_program(path)

        self.assertEqual(run.stderr, f"Datei kann nicht gelesen werden: {path}\n")
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.returncode, 1)

    def test_a_path_that_cannot_be_read_is_named_and_exits_1(self):
        with tempfile.TemporaryDirectory() as directory:
            run = run_program(Path(directory))

        self.assertEqual(run.stderr, f"Datei kann nicht gelesen werden: {directory}\n")
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.returncode, 1)

    def test_a_call_without_exactly_one_path_prints_the_usage_and_exits_2(self):
        self.assert_usage((), ("a.csv", "b.csv"))

    def test_an_unknown_option_prints_the_usage_and_exits_2(self):
        self.assert_usage(("--jahr=2026",), ("--foo",), ("--help",), ("-h",))

    def test_the_year_option_works_before_and_after_the_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(
                csv_bytes("31.12.2025;1,00;Essen", "01.01.2026;2,00;Essen")
            )
            for arguments in (("--jahr", "2026", path), (path, "--jahr", "2026")):
                with self.subTest(arguments=arguments):
                    run = run_program(*arguments)

                    self.assertEqual(
                        run.stdout, "01.2026\n  Essen  2,00\n  Summe  2,00\n"
                    )
                    self.assertEqual(run.stderr, "")
                    self.assertEqual(run.returncode, 0)

    def assert_usage(self, *calls):
        for arguments in calls:
            with self.subTest(arguments=arguments):
                run = run_program(*arguments)

                self.assertEqual(run.stderr, USAGE)
                self.assertEqual(run.stdout, "")
                self.assertEqual(run.returncode, 2)

    def test_the_year_option_without_a_value_prints_the_usage_and_exits_2(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;1,00;Essen"))

            self.assert_usage((path, "--jahr"))

    def test_a_year_of_anything_but_four_digits_prints_the_usage_and_exits_2(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;1,00;Essen"))

            # int() reads all but the first two; the digits of the last are not 0-9.
            values = (
                "",
                "abcd",
                "26",
                "02026",
                " 2026",
                "2026 ",
                "+2026",
                "2_026",
                "٢٠٢٦",
            )
            self.assert_usage(*((path, "--jahr", value) for value in values))

    def test_the_year_option_given_twice_prints_the_usage_and_exits_2(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;1,00;Essen"))

            self.assert_usage(
                ("--jahr", "2026", path, "--jahr", "2026"),
                (path, "--jahr", "2025", "--jahr", "2026"),
            )

    def test_the_total_option_works_beside_the_year_option_in_either_order(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(
                csv_bytes("31.12.2025;1,00;Essen", "01.01.2026;2,00;Essen")
            )
            for arguments in (
                ("--gesamt", "--jahr", "2026", path),
                ("--jahr", "2026", "--gesamt", path),
                (path, "--jahr", "2026", "--gesamt"),
            ):
                with self.subTest(arguments=arguments):
                    run = run_program(*arguments)

                    self.assertEqual(
                        run.stdout,
                        "01.2026\n  Essen  2,00\n  Summe  2,00\n"
                        "\n"
                        "Gesamt\n  Essen  2,00\n  Summe  2,00\n",
                    )
                    self.assertEqual(run.stderr, "")
                    self.assertEqual(run.returncode, 0)

    def test_the_total_option_works_without_a_year(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;2,00;Essen"))

            run = run_program(path, "--gesamt")

        self.assertEqual(
            run.stdout,
            "01.2026\n  Essen  2,00\n  Summe  2,00\n"
            "\n"
            "Gesamt\n  Essen  2,00\n  Summe  2,00\n",
        )
        self.assertEqual(run.stderr, "")
        self.assertEqual(run.returncode, 0)

    def test_the_total_option_given_twice_prints_the_usage_and_exits_2(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;1,00;Essen"))

            self.assert_usage(("--gesamt", path, "--gesamt"))

    def test_the_csv_option_writes_the_csv_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;2,00;Essen", "01.01.2025;3,00;Kino"))
            for arguments in (
                (path, "--csv", "--jahr", "2026"),
                ("--jahr", "2026", "--csv", path),
            ):
                with self.subTest(arguments=arguments):
                    run = run_program(*arguments)

                    self.assertEqual(
                        run.stdout, "Monat;Kategorie;Betrag\n01.2026;Essen;2,00\n"
                    )
                    self.assertEqual(run.stderr, "")
                    self.assertEqual(run.returncode, 0)

    def test_csv_together_with_total_prints_the_usage_and_exits_2(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;1,00;Essen"))

            self.assert_usage(("--csv", "--gesamt", path), (path, "--gesamt", "--csv"))

    def test_the_csv_option_given_twice_prints_the_usage_and_exits_2(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;1,00;Essen"))

            self.assert_usage(("--csv", path, "--csv"))

    def test_the_newest_option_works_before_and_after_the_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(
                csv_bytes("31.12.2025;1,00;Essen", "01.01.2026;2,00;Essen")
            )
            for arguments in (("--neueste", path), (path, "--neueste")):
                with self.subTest(arguments=arguments):
                    run = run_program(*arguments)

                    self.assertEqual(
                        run.stdout,
                        "01.2026\n  Essen  2,00\n  Summe  2,00\n"
                        "\n"
                        "12.2025\n  Essen  1,00\n  Summe  1,00\n",
                    )
                    self.assertEqual(run.stderr, "")
                    self.assertEqual(run.returncode, 0)

    def test_the_newest_option_works_beside_the_csv_option(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(
                csv_bytes("31.12.2025;1,00;Essen", "01.01.2026;2,00;Essen")
            )

            run = run_program("--csv", path, "--neueste")

        self.assertEqual(
            run.stdout,
            "Monat;Kategorie;Betrag\n01.2026;Essen;2,00\n12.2025;Essen;1,00\n",
        )
        self.assertEqual(run.stderr, "")
        self.assertEqual(run.returncode, 0)

    def test_the_newest_option_works_beside_the_year_and_total_options(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(
                csv_bytes(
                    "31.12.2025;4,00;Essen",
                    "01.01.2026;1,00;Essen",
                    "01.02.2026;2,00;Essen",
                )
            )

            run = run_program(path, "--neueste", "--jahr", "2026", "--gesamt")

        lines = run.stdout.splitlines()
        headings = [line for line in lines if line and line[0] != " "]
        self.assertEqual(headings, ["02.2026", "01.2026", "Gesamt"])
        self.assertEqual(run.stderr, "")
        self.assertEqual(run.returncode, 0)

    def test_the_newest_option_given_twice_prints_the_usage_and_exits_2(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ausgaben.csv")
            path.write_bytes(csv_bytes("01.01.2026;1,00;Essen"))

            self.assert_usage(("--neueste", path, "--neueste"))


if __name__ == "__main__":
    unittest.main()
