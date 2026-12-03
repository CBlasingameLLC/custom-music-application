"""A small Excel workbook writer (.xlsx) that needs nothing but the standard library: sheets of text, numbers, dates and lengths, a bold header row that stays on the screen, a filter on every
column, column widths, and the number formats a library needs. Rows are written one at a time, so a big library does not have to fit in memory.

An .xlsx file is a zip of XML files (ECMA-376, SpreadsheetML). Text is written inline (no table of shared strings), which Excel, LibreOffice, Numbers and Google Sheets all read. A text cell is
never a formula, whatever it starts with: Excel only reads a formula from a cell that is written as one."""

from __future__ import annotations

import datetime as dt
import math
import re
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

MAX_ROWS = 1_048_576  # what a sheet holds, with its header
MAX_COLUMNS = 16_384
MAX_TEXT = 32_767  # characters in a cell
MAX_NAME = 31  # characters in the name of a sheet
EPOCH = dt.date(1899, 12, 30)  # (Excel counts days from here; it thinks 1900 had a 29th of February, so no day before the 1st of March 1900 is written)
FIRST_DAY = (dt.date(1900, 3, 1) - EPOCH).days
NAME_NOT_ALLOWED = re.compile(r"[\[\]:*?/\\]")
XML_NOT_ALLOWED = re.compile("[^\t\n\r\x20-" + chr(0xD7FF) + chr(0xE000) + "-" + chr(0xFFFD) + chr(0x10000) + "-" + chr(0x10FFFF) + "]")  # (what XML 1.0 has no room for: control characters, halves of surrogate pairs, and the two characters that are not characters)

# The kinds of column, and the style (a line of xl/styles.xml) a cell of that kind has.
STYLES = {"text": 0, "header": 1, "plain": 2, "count": 3, "decimal": 4, "date": 5, "length": 6}
KINDS = tuple(kind for kind in STYLES if kind != "header")

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
ROWS_AT_A_TIME = 500


@dataclass(frozen=True)
class Column:
    """A column: its title, what its cells are (`text`, `plain` (1999), `count` (1,999), `decimal` (1999.5), `date`, or `length` (seconds, shown as 3:45)), and how wide it is, in characters."""

    title: str
    kind: str = "text"
    width: float = 14.0


@dataclass
class Sheet:
    name: str
    columns: Sequence[Column]
    rows: Iterable[Sequence[Any]]  # a cell is None (empty), a string, a number, or (for a `date` column) a date or datetime


@dataclass
class Written:
    """What went into one sheet: its name, how many rows (not counting the header), and whether rows were left out because a sheet cannot hold more."""

    name: str
    rows: int
    cut: bool = False


def sheet_name(name: str, taken: Iterable[str] = ()) -> str:
    """A name that Excel accepts for a sheet: at most 31 characters, none of `[ ] : * ? / \\`, not starting or ending with an apostrophe, not empty, and not one of those `taken` (in any case)."""
    clean = NAME_NOT_ALLOWED.sub(" ", XML_NOT_ALLOWED.sub("", name)).strip().strip("'").strip() or "Sheet"
    clean = clean[:MAX_NAME].strip().strip("'").strip() or "Sheet"
    used = {other.casefold() for other in taken}
    candidate, number = clean, 1
    while candidate.casefold() in used:
        number += 1
        tail = f" ({number})"
        candidate = clean[: MAX_NAME - len(tail)].rstrip() + tail
    return candidate


def letters(index: int) -> str:
    """The letters of a column, counting from 1: A, B, ... Z, AA, ..."""
    out = ""
    while index > 0:
        index, rest = divmod(index - 1, 26)
        out = chr(65 + rest) + out
    return out


def _escape(text: str) -> str:
    """Text for the inside of an element. A carriage return is written as a character reference, or a reader would take it for the end of a line and turn it into a line feed."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


def _inline(ref: str, text: str, style: int) -> str:
    """A text cell. Characters that XML cannot hold are dropped, and a cell never holds more than Excel allows."""
    text = _escape(XML_NOT_ALLOWED.sub("", text)[:MAX_TEXT])
    if not text:
        return ""
    keep = ' xml:space="preserve"' if text != text.strip() or "\n" in text else ""
    mark = f' s="{style}"' if style else ""
    return f'<c r="{ref}" t="inlineStr"{mark}><is><t{keep}>{text}</t></is></c>'


def _serial(value: dt.date | dt.datetime) -> float | None:
    """The number Excel keeps a date or a moment as: days since 1899-12-30, and the part of a day after midnight. None for a date it cannot keep."""
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        days = (value.date() - EPOCH).days
        seconds = value.hour * 3600 + value.minute * 60 + value.second + value.microsecond / 1_000_000
        return days + seconds / 86_400 if days >= FIRST_DAY else None
    days = (value - EPOCH).days
    return float(days) if days >= FIRST_DAY else None


def _number(ref: str, kind: str, value: Any) -> str:
    """A number cell, or none (for a value that is not a number Excel can keep: it is left empty)."""
    if isinstance(value, bool):
        raise TypeError(f"{ref}: a yes or no is written as text")
    if isinstance(value, (dt.date, dt.datetime)):
        number = _serial(value)
    elif isinstance(value, (int, float)):
        number = float(value) / 86_400 if kind == "length" else value
    else:
        raise TypeError(f"{ref}: cannot write a {type(value).__name__}")
    if number is None or (isinstance(number, float) and not math.isfinite(number)):
        return ""
    return f'<c r="{ref}" s="{STYLES[kind]}"><v>{number!r}</v></c>'


def _row(number: int, columns: Sequence[Column], values: Sequence[Any]) -> str:
    cells = []
    for index, (column, value) in enumerate(zip(columns, values), start=1):
        if value is None:
            continue
        ref = f"{letters(index)}{number}"
        if isinstance(value, str) or column.kind == "text":
            cell = _inline(ref, str(value), STYLES["text"])
        else:
            cell = _number(ref, column.kind, value)
        if cell:
            cells.append(cell)
    return f'<row r="{number}">{"".join(cells)}</row>' if cells else f'<row r="{number}"/>'


def _sheet_head(columns: Sequence[Column], selected: bool) -> str:
    # (a column is never narrower than its title and the room that bold type and the filter's arrow take: a header that wrapped would not fit in its row)
    widths = "".join(f'<col min="{n}" max="{n}" width="{max(column.width, len(column.title) + 3):g}" customWidth="1"/>' for n, column in enumerate(columns, start=1))
    header = "".join(_inline(f"{letters(n)}1", column.title, STYLES["header"]) or f'<c r="{letters(n)}1" s="{STYLES["header"]}"/>' for n, column in enumerate(columns, start=1))
    view = '<sheetView workbookViewId="0"' + (' tabSelected="1"' if selected else "") + '><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>' \
        '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView>'
    return (
        f'{HEAD}<worksheet xmlns="{NS}"><sheetViews>{view}</sheetViews><sheetFormatPr defaultRowHeight="15"/><cols>{widths}</cols>'
        f'<sheetData><row r="1" ht="21" customHeight="1">{header}</row>'
    )


def _write_sheet(archive: zipfile.ZipFile, path: str, sheet: Sheet, selected: bool, on_row: Callable[[int], None] | None) -> Written:
    columns = list(sheet.columns)[:MAX_COLUMNS]
    for column in columns:
        if column.kind not in KINDS:
            raise ValueError(f"{column.title}: there is no kind of column called {column.kind!r}")
    count, cut = 0, False
    with archive.open(path, "w", force_zip64=True) as out:
        out.write(_sheet_head(columns, selected).encode("utf-8"))
        batch: list[str] = []
        for values in sheet.rows:
            if count + 1 >= MAX_ROWS:
                cut = True
                break
            count += 1
            batch.append(_row(count + 1, columns, values))
            if len(batch) >= ROWS_AT_A_TIME:
                out.write("".join(batch).encode("utf-8"))
                batch = []
                if on_row:
                    on_row(count)
        if batch:
            out.write("".join(batch).encode("utf-8"))
        last = f"{letters(len(columns))}{count + 1}"
        out.write(f'</sheetData><autoFilter ref="A1:{last}"/></worksheet>'.encode("utf-8"))
    if on_row:
        on_row(count)
    return Written(sheet.name, count, cut)


def _styles() -> str:
    def xf(number_format: int) -> str:
        return f'<xf numFmtId="{number_format}" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'

    return (
        f'{HEAD}<styleSheet xmlns="{NS}">'
        '<numFmts count="3"><numFmt numFmtId="164" formatCode="0.0"/><numFmt numFmtId="165" formatCode="yyyy\\-mm\\-dd"/><numFmt numFmtId="166" formatCode="[h]:mm:ss"/></numFmts>'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFE4E4F4"/><bgColor indexed="64"/></patternFill></fill></fills>'
        '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border><left/><right/><top/><bottom style="thin"><color auto="1"/></bottom><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="7">'
        + '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        + '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        + xf(1) + xf(3) + xf(164) + xf(165) + xf(166)
        + '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
    )


def _quote(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def write_workbook(target: str | Path | IO[bytes], sheets: Sequence[Sheet], on_row: Callable[[str, int], None] | None = None) -> list[Written]:
    """Write these sheets as an Excel workbook, in the order given. `on_row(sheet name, rows written so far)` is told now and then. A sheet that has more rows than Excel holds is cut, and says so."""
    if not sheets:
        raise ValueError("a workbook has at least one sheet")
    names: list[str] = []
    for sheet in sheets:
        names.append(sheet_name(sheet.name, names))
    written: list[Written] = []
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        kinds = "".join(
            f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for n in range(1, len(sheets) + 1)
        )
        archive.writestr(
            "[Content_Types].xml",
            f'{HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f'{kinds}<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        )
        archive.writestr(
            "_rels/.rels",
            f'{HEAD}<Relationships xmlns="{NS_RELS}"><Relationship Id="rId1" Type="{NS_R}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        for number, (sheet, name) in enumerate(zip(sheets, names), start=1):
            progress = (lambda rows, name=name: on_row(name, rows)) if on_row else None
            written.append(_write_sheet(archive, f"xl/worksheets/sheet{number}.xml", Sheet(name, sheet.columns, sheet.rows), number == 1, progress))
        listed = "".join(f'<sheet name="{_escape(name)}" sheetId="{n}" r:id="rId{n}"/>' for n, name in enumerate(names, start=1))
        filters = "".join(
            f'<definedName name="_xlnm._FilterDatabase" localSheetId="{n}" hidden="1">{_escape(_quote(done.name))}!$A$1:${letters(min(len(sheet.columns), MAX_COLUMNS))}${done.rows + 1}</definedName>'
            for n, (sheet, done) in enumerate(zip(sheets, written))
        )
        archive.writestr(
            "xl/workbook.xml",
            f'{HEAD}<workbook xmlns="{NS}" xmlns:r="{NS_R}"><bookViews><workbookView xWindow="0" yWindow="0" windowWidth="28800" windowHeight="16000" activeTab="0"/></bookViews>'
            f"<sheets>{listed}</sheets><definedNames>{filters}</definedNames></workbook>",
        )
        links = "".join(f'<Relationship Id="rId{n}" Type="{NS_R}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets) + 1))
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f'{HEAD}<Relationships xmlns="{NS_RELS}">{links}<Relationship Id="rId{len(sheets) + 1}" Type="{NS_R}/styles" Target="styles.xml"/></Relationships>',
        )
        archive.writestr("xl/styles.xml", _styles())
    return written
