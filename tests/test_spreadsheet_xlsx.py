"""The Excel workbook writer: what a workbook holds (read back with nothing but the standard library, and by openpyxl when it is there), how every kind of cell is written, what is
left out because Excel cannot hold it, and that a name that looks like a formula never is one."""

from __future__ import annotations

import datetime as dt
import io

import pytest

from musictoolkit.spreadsheet import xlsx
from musictoolkit.spreadsheet.xlsx import Column, Sheet
from tests import xlsx_support


def make(*sheets: Sheet, **kwargs) -> bytes:
    out = io.BytesIO()
    xlsx.write_workbook(out, sheets, **kwargs)
    return out.getvalue()


def one(columns: list[Column], rows: list[list]) -> xlsx_support.Sheet:
    return xlsx_support.read(make(Sheet("Data", columns, rows))).sheets[0]


TEXT, PLAIN, COUNT, DECIMAL, DATE, LENGTH = (Column(name, kind) for name, kind in [("T", "text"), ("P", "plain"), ("C", "count"), ("D", "decimal"), ("Dt", "date"), ("L", "length")])


# ============================================================================================================================== the parts of a workbook


def test_a_workbook_is_the_zip_of_parts_that_excel_asks_for() -> None:
    book = xlsx_support.read(make(Sheet("One", [TEXT], [["a"]]), Sheet("Two", [TEXT], [["b"]])))

    assert book.names[0] == "[Content_Types].xml"
    assert sorted(book.names) == sorted(["[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/styles.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"])
    types = book.parts["[Content_Types].xml"]
    assert types.count("worksheet+xml") == 2 and "spreadsheetml.sheet.main+xml" in types and "spreadsheetml.styles+xml" in types
    assert 'Target="xl/workbook.xml"' in book.parts["_rels/.rels"]
    assert 'Target="worksheets/sheet2.xml"' in book.parts["xl/_rels/workbook.xml.rels"] and 'Target="styles.xml"' in book.parts["xl/_rels/workbook.xml.rels"]


def test_the_sheets_are_in_the_order_given_and_the_first_is_the_one_that_opens() -> None:
    book = xlsx_support.read(make(Sheet("Albums", [TEXT], [["a"]]), Sheet("Songs", [TEXT], [["b"]]), Sheet("Artists", [TEXT], [["c"]])))

    assert [sheet.name for sheet in book.sheets] == ["Albums", "Songs", "Artists"]
    assert [sheet.selected for sheet in book.sheets] == [True, False, False]
    assert 'activeTab="0"' in book.parts["xl/workbook.xml"]


def test_the_header_is_bold_stays_on_the_screen_and_has_a_filter_on_every_column() -> None:
    sheet = one([Column("Artist", width=30), Column("Songs", "count", 8)], [["A", 1], ["B", 2], ["C", 3]])

    assert [(cell.value, cell.bold) for cell in sheet.rows[0]] == [("Artist", True), ("Songs", True)]
    assert all(not cell.bold for row in sheet.rows[1:] for cell in row)
    assert sheet.freeze == "A2" and sheet.split == 1 and sheet.filter == "A1:B4" and sheet.widths == [30.0, 8.0]


def test_the_first_row_is_a_little_taller_and_the_cursor_starts_below_it() -> None:
    sheet = one([TEXT], [["a"]])

    assert '<row r="1" ht="21" customHeight="1">' in sheet.xml and '<row r="2">' in sheet.xml
    assert '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/>' in sheet.xml and '<sheetFormatPr defaultRowHeight="15"/>' in sheet.xml
    assert sheet.xml.index("<sheetViews>") < sheet.xml.index("<sheetFormatPr") < sheet.xml.index("<cols>") < sheet.xml.index("<sheetData>") < sheet.xml.index("<autoFilter")


def test_the_counts_in_the_styles_are_the_counts_of_what_is_there() -> None:
    styles = xlsx_support.ET.fromstring(xlsx_support.read(make(Sheet("Data", [TEXT], []))).parts["xl/styles.xml"])

    found = {child.tag.split("}")[1]: (int(child.get("count")), len(list(child))) for child in styles}
    assert found == {"numFmts": (3, 3), "fonts": (2, 2), "fills": (3, 3), "borders": (2, 2), "cellStyleXfs": (1, 1), "cellXfs": (7, 7), "cellStyles": (1, 1)}


def test_a_column_is_as_wide_as_it_is_asked_to_be_and_never_narrower_than_its_title() -> None:
    sheet = one([Column("Artist", width=30), Column("Without audio", "count", 9), Column("A", "count", 2), Column("Bitrate (kbps)", "plain", 14)], [])

    assert sheet.widths == [30.0, 16.0, 4.0, 17.0]


def test_the_filter_is_kept_by_a_hidden_name_that_covers_the_rows_that_were_written() -> None:
    book = xlsx_support.read(make(Sheet("Albums", [TEXT, TEXT], [["a", "b"]] * 5), Sheet("It's here", [TEXT], [])))

    assert book.filters == ["'Albums'!$A$1:$B$6", "'It''s here'!$A$1:$A$1"]
    assert 'localSheetId="0"' in book.parts["xl/workbook.xml"] and 'localSheetId="1"' in book.parts["xl/workbook.xml"] and 'hidden="1"' in book.parts["xl/workbook.xml"]


def test_a_sheet_with_no_rows_is_a_header_and_nothing_else() -> None:
    sheet = one([TEXT, PLAIN], [])

    assert sheet.values() == [["T", "P"]] and sheet.filter == "A1:B1"


def test_the_limits_are_those_of_excel() -> None:
    assert (xlsx.MAX_ROWS, xlsx.MAX_COLUMNS, xlsx.MAX_TEXT, xlsx.MAX_NAME) == (1_048_576, 16_384, 32_767, 31)


def test_every_part_that_the_content_types_name_is_in_the_file_and_every_part_is_named() -> None:
    book = xlsx_support.read(make(Sheet("One", [TEXT], []), Sheet("Two", [TEXT], [])))

    types = xlsx_support.ET.fromstring(book.parts["[Content_Types].xml"])
    named = {item.get("PartName") for item in types if item.tag.endswith("Override")}
    assert named == {"/xl/workbook.xml", "/xl/styles.xml", "/xl/worksheets/sheet1.xml", "/xl/worksheets/sheet2.xml"}
    assert named == {"/" + name for name in book.names if not name.endswith(".rels") and name != "[Content_Types].xml"}


def test_a_workbook_needs_a_sheet() -> None:
    with pytest.raises(ValueError, match="at least one sheet"):
        xlsx.write_workbook(io.BytesIO(), [])


def test_it_is_written_to_a_file_by_its_path(tmp_path) -> None:
    where = tmp_path / "out.xlsx"

    xlsx.write_workbook(where, [Sheet("Data", [TEXT], [["a"]])])

    assert xlsx_support.read(where.read_bytes()).sheets[0].values() == [["T"], ["a"]]


# ============================================================================================================================== the cells


def test_each_kind_of_column_is_written_as_what_it_is_with_the_number_format_of_its_kind() -> None:
    sheet = one([TEXT, PLAIN, COUNT, DECIMAL, DATE, LENGTH], [["Fairport", 1969, 1234567, 12.5, dt.date(2024, 5, 1), 225]])

    cells = sheet.rows[1]
    assert [cell.value for cell in cells] == ["Fairport", 1969, 1234567, 12.5, 45413, 225 / 86400]
    assert [cell.format for cell in cells] == ["General", "0", "#,##0", "0.0", "yyyy\\-mm\\-dd", "[h]:mm:ss"]
    assert [cell.inline for cell in cells] == [True, False, False, False, False, False]


def test_a_moment_is_a_day_and_the_part_of_the_day_after_midnight() -> None:
    sheet = one([DATE], [[dt.datetime(2024, 5, 1, 13, 30)], [dt.datetime(2024, 5, 1, 0, 0, 0, 500_000)], [dt.date(1900, 3, 1)], [dt.date(2024, 5, 1)]])

    values = [row[0].value for row in sheet.rows[1:]]
    assert values == [45413 + 13.5 / 24, 45413 + 0.5 / 86400, 61, 45413]


def test_a_moment_with_a_time_zone_is_written_as_the_time_in_utc() -> None:
    east = dt.timezone(dt.timedelta(hours=2))

    sheet = one([DATE], [[dt.datetime(2024, 5, 1, 1, 0, tzinfo=east)]])

    assert sheet.rows[1][0].value == 45412 + 23 / 24


def test_the_first_moment_that_excel_can_keep_is_the_start_of_march_1900() -> None:
    sheet = one([DATE], [[dt.datetime(1900, 3, 1)], [dt.date(1900, 3, 1)], [dt.datetime(1900, 2, 28, 23, 59, 59)], [dt.date(1900, 2, 28)]])

    assert [row[0].value if row else None for row in sheet.rows[1:]] == [61, 61, None, None]


def test_a_date_that_excel_cannot_keep_is_left_empty() -> None:
    sheet = one([DATE, TEXT], [[dt.date(1900, 2, 28), "a"], [dt.datetime(1850, 1, 1), "b"]])

    assert sheet.values()[1:] == [["a"], ["b"]], "the cell is not there, and the next one is where it was"
    assert [cell.ref for cell in sheet.rows[1]] == ["B2"]


def test_a_number_that_is_not_one_is_left_empty() -> None:
    sheet = one([DECIMAL, DECIMAL, DECIMAL, TEXT], [[float("nan"), float("inf"), float("-inf"), "x"]])

    assert [cell.ref for cell in sheet.rows[1]] == ["D2"]


def test_nothing_is_an_empty_cell_and_a_row_of_nothing_is_an_empty_row() -> None:
    sheet = one([TEXT, PLAIN, TEXT], [["a", None, "c"], [None, None, None], ["", 5, ""]])

    assert [[cell.ref for cell in row] for row in sheet.rows[1:]] == [["A2", "C2"], [], ["B4"]]
    assert 'r="3"/>' in sheet.xml


def test_a_zero_is_a_number_and_not_nothing() -> None:
    sheet = one([COUNT, DECIMAL, LENGTH], [[0, 0.0, 0]])

    assert [cell.value for cell in sheet.rows[1]] == [0, 0.0, 0]


def test_a_string_in_a_column_of_numbers_is_text() -> None:
    sheet = one([COUNT, DATE], [["n/a", "unknown"]])

    assert [(cell.value, cell.inline) for cell in sheet.rows[1]] == [("n/a", True), ("unknown", True)]


def test_a_yes_or_no_is_not_a_number() -> None:
    with pytest.raises(TypeError, match="written as text"):
        make(Sheet("Data", [PLAIN], [[True]]))


def test_something_that_is_no_cell_at_all_is_refused() -> None:
    with pytest.raises(TypeError, match="cannot write a list"):
        make(Sheet("Data", [PLAIN], [[[1]]]))


def test_a_kind_of_column_that_there_is_not_is_refused() -> None:
    with pytest.raises(ValueError, match="no kind of column called 'money'"):
        make(Sheet("Data", [Column("Price", "money")], []))
    with pytest.raises(ValueError, match="no kind of column called 'header'"):
        make(Sheet("Data", [Column("Price", "header")], []))


def test_a_row_that_is_shorter_than_the_columns_is_written_as_far_as_it_goes() -> None:
    sheet = one([TEXT, TEXT, TEXT], [["a"], ["a", "b", "c", "d"]])

    assert sheet.values()[1:] == [["a"], ["a", "b", "c"]]


# ============================================================================================================================== text


def test_text_is_written_as_it_is_with_what_xml_reserves_made_safe() -> None:
    sheet = one([TEXT], [["Tom & Jerry <the album> \"quoted\" 'single'"], ["a]]>b"]])

    assert sheet.values()[1:] == [["Tom & Jerry <the album> \"quoted\" 'single'"], ["a]]>b"]]
    assert "&amp;" in sheet.xml and "&lt;the album&gt;" in sheet.xml


def test_what_xml_cannot_hold_is_dropped_and_the_rest_is_kept() -> None:
    sheet = one([TEXT], [["a\x00b\x01c\x0bd\x1fe" + chr(0xFFFE) + chr(0xFFFF)], ["x\udcffy"], ["tab\there\nnew\rline"], ["emoji \U0001f3b5 and café 中文"]])

    assert sheet.values()[1:] == [["abcde"], ["xy"], ["tab\there\nnew\rline"], ["emoji \U0001f3b5 and café 中文"]]


def test_leading_and_trailing_spaces_and_new_lines_are_kept() -> None:
    sheet = one([TEXT], [["  padded  "], ["two\nlines"], ["plain"]])

    assert sheet.values()[1:] == [["  padded  "], ["two\nlines"], ["plain"]]
    assert sheet.xml.count('xml:space="preserve"') == 2


def test_text_is_cut_where_excel_cuts_it() -> None:
    long = "x" * (xlsx.MAX_TEXT + 100)

    sheet = one([TEXT], [[long], ["y" * xlsx.MAX_TEXT]])

    assert [len(row[0].value) for row in sheet.rows[1:]] == [xlsx.MAX_TEXT, xlsx.MAX_TEXT]


def test_text_that_is_all_what_xml_cannot_hold_is_an_empty_cell() -> None:
    sheet = one([TEXT, TEXT], [["\x00\x01", "b"]])

    assert [cell.ref for cell in sheet.rows[1]] == ["B2"]


@pytest.mark.parametrize("text", ["=SUM(1,2)", "+1+1", "-2+3", "@SUM(1)", "=HYPERLINK(\"http://example.com\",\"x\")", "\t=1+1", "=cmd|' /C calc'!A0"])
def test_text_that_looks_like_a_formula_is_text_and_runs_nothing(text: str) -> None:
    sheet = one([TEXT, PLAIN], [[text, 1]])

    cell = sheet.rows[1][0]
    assert (cell.value, cell.inline, cell.formula) == (text.replace("\t", "\t"), True, False)
    assert "<f>" not in sheet.xml and "<f " not in sheet.xml


def test_a_title_is_text_whatever_it_is() -> None:
    sheet = one([Column("=1+1"), Column("a & b")], [["x", "y"]])

    assert [cell.value for cell in sheet.rows[0]] == ["=1+1", "a & b"] and not any(cell.formula for cell in sheet.rows[0])


# ============================================================================================================================== names of sheets


@pytest.mark.parametrize(
    ("name", "taken", "expected"),
    [
        ("Albums", [], "Albums"),
        ("A/B\\C:D*E?F[G]H", [], "A B C D E F G H"),
        ("'Quoted'", [], "Quoted"),
        ("It's fine", [], "It's fine"),
        ("", [], "Sheet"),
        ("   ", [], "Sheet"),
        ("///", [], "Sheet"),
        ("x" * 40, [], "x" * 31),
        ("Albums", ["albums"], "Albums (2)"),
        ("Albums", ["Albums", "ALBUMS (2)"], "Albums (3)"),
        ("x" * 40, ["x" * 31], "x" * 27 + " (2)"),
        ("a\x00b", [], "ab"),
        ("'", [], "Sheet"),
        ("'" + "x" * 40, [], "x" * 31),
        ("x" * 30 + "' '", [], "x" * 30),
    ],
)
def test_the_name_of_a_sheet_is_one_that_excel_accepts(name: str, taken: list[str], expected: str) -> None:
    assert xlsx.sheet_name(name, taken) == expected


def test_a_sheet_name_with_what_xml_reserves_is_written_safely_in_the_workbook_and_in_its_filter() -> None:
    book = xlsx_support.read(make(Sheet("Tom & Jerry <1>", [TEXT], [["a"]])))

    assert [sheet.name for sheet in book.sheets] == ["Tom & Jerry <1>"] and book.filters == ["'Tom & Jerry <1>'!$A$1:$A$2"]


def test_two_sheets_of_one_name_are_told_apart() -> None:
    book = xlsx_support.read(make(Sheet("Data", [TEXT], []), Sheet("DATA", [TEXT], []), Sheet("data", [TEXT], [])))

    assert [sheet.name for sheet in book.sheets] == ["Data", "DATA (2)", "data (3)"]


@pytest.mark.parametrize(("index", "expected"), [(1, "A"), (26, "Z"), (27, "AA"), (52, "AZ"), (53, "BA"), (702, "ZZ"), (703, "AAA"), (16384, "XFD")])
def test_columns_are_lettered_as_a_spreadsheet_letters_them(index: int, expected: str) -> None:
    assert xlsx.letters(index) == expected


def test_the_columns_of_a_wide_sheet_have_their_letters() -> None:
    sheet = one([Column(f"c{n}") for n in range(30)], [[str(n) for n in range(30)]])

    assert [cell.ref for cell in sheet.rows[1]][-5:] == ["Z2", "AA2", "AB2", "AC2", "AD2"] and sheet.filter == "A1:AD2"


# ============================================================================================================================== what a sheet can hold


def test_a_sheet_is_cut_where_excel_cuts_it_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xlsx, "MAX_ROWS", 5)
    out = io.BytesIO()

    done = xlsx.write_workbook(out, [Sheet("Data", [TEXT], ([str(n)] for n in range(100))), Sheet("Short", [TEXT], [["a"], ["b"], ["c"], ["d"]])])

    assert [(item.name, item.rows, item.cut) for item in done] == [("Data", 4, True), ("Short", 4, False)]
    book = xlsx_support.read(out.getvalue())
    assert book.sheets[0].values() == [["T"], ["0"], ["1"], ["2"], ["3"]] and book.sheets[0].filter == "A1:A5"
    assert book.filters[0].endswith("$A$1:$A$5")


def test_the_columns_that_do_not_fit_are_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xlsx, "MAX_COLUMNS", 3)

    sheet = one([Column(f"c{n}") for n in range(6)], [["1", "2", "3", "4", "5", "6"]])

    assert sheet.values() == [["c0", "c1", "c2"], ["1", "2", "3"]] and sheet.filter == "A1:C2" and len(sheet.widths) == 3


def test_the_rows_are_read_as_they_are_written_and_never_all_at_once() -> None:
    made: list[int] = []

    def rows():
        for number in range(1200):
            made.append(number)
            yield [str(number)]

    seen: list[int] = []
    xlsx.write_workbook(io.BytesIO(), [Sheet("Data", [TEXT], rows())], on_row=lambda name, count: seen.append(count))

    assert len(made) == 1200 and seen == [500, 1000, 1200, 1200][: len(seen)] and seen[:3] == [500, 1000, 1200]


def test_progress_is_told_with_the_name_of_the_sheet() -> None:
    told: list[tuple[str, int]] = []

    xlsx.write_workbook(io.BytesIO(), [Sheet("A", [TEXT], [["a"]] * 3), Sheet("B", [TEXT], [["b"]] * 2)], on_row=lambda name, count: told.append((name, count)))

    assert told == [("A", 3), ("B", 2)]


def test_what_was_written_is_told_for_each_sheet() -> None:
    done = xlsx.write_workbook(io.BytesIO(), [Sheet("A", [TEXT], [["a"]] * 3), Sheet("A", [TEXT], [])])

    assert [(item.name, item.rows, item.cut) for item in done] == [("A", 3, False), ("A (2)", 0, False)]


# ============================================================================================================================== another reader


def test_another_program_reads_the_workbook_the_same_way(tmp_path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    where = tmp_path / "out.xlsx"
    columns = [Column("Artist", width=30), Column("Year", "plain", 8), Column("Songs", "count", 8), Column("Size (MB)", "decimal", 10), Column("Added", "date", 12), Column("Length", "length", 10)]
    xlsx.write_workbook(where, [Sheet("Albums", columns, [["Catherine Wheel & <Co>", 1996, 1234, 12.5, dt.date(2024, 5, 1), 225], ["=SUM(1,2)", None, 5, None, dt.datetime(2024, 5, 1, 13, 30), 3725]])])

    sheet = openpyxl.load_workbook(where)["Albums"]

    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == "A1:F3"
    assert [sheet.column_dimensions[letter].width for letter in "ABCDEF"] == [30.0, 8.0, 8.0, 12.0, 12.0, 10.0]  # (the title of the fourth is wider than the 10 it was given)
    assert [cell.value for cell in sheet[1]] == ["Artist", "Year", "Songs", "Size (MB)", "Added", "Length"] and all(cell.font.b for cell in sheet[1])
    first, second = ([cell.value for cell in row] for row in sheet.iter_rows(min_row=2))
    assert first == ["Catherine Wheel & <Co>", 1996, 1234, 12.5, dt.datetime(2024, 5, 1), dt.timedelta(seconds=225)]
    assert second == ["=SUM(1,2)", None, 5, None, dt.datetime(2024, 5, 1, 13, 30), dt.timedelta(seconds=3725)]
    assert sheet["A3"].data_type == "s", "a name that looks like a formula is a string"
    assert [cell.number_format for cell in sheet[2]] == ["General", "0", "#,##0", "0.0", "yyyy\\-mm\\-dd", "[h]:mm:ss"]
