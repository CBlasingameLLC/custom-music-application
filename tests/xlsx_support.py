"""Reading an .xlsx file back with nothing but the standard library, so that the tests can say what a workbook holds (and that its XML is XML)."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from typing import Any
from xml.etree import ElementTree as ET

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
BUILT_IN = {0: "General", 1: "0", 3: "#,##0", 46: "[h]:mm:ss"}


@dataclass
class Cell:
    ref: str
    value: Any  # text, int, float, or None
    format: str  # the number format code of its style ("General" for text)
    bold: bool = False
    inline: bool = False
    formula: bool = False


@dataclass
class Sheet:
    name: str
    rows: list[list[Cell]] = field(default_factory=list)
    freeze: str | None = None  # the cell at the top left of what scrolls
    split: int = 0  # how many rows stay on the screen
    filter: str | None = None
    widths: list[float] = field(default_factory=list)
    selected: bool = False
    xml: str = ""

    def values(self) -> list[list[Any]]:
        """What each row has, left to right: a cell that is not there is not in the list."""
        return [[cell.value for cell in row] for row in self.rows]

    def grid(self) -> list[list[Cell | None]]:
        """The rows as a table as wide as the header: None where a row has no cell."""
        width = len(self.rows[0]) if self.rows else 0
        table: list[list[Cell | None]] = []
        for row in self.rows:
            line: list[Cell | None] = [None] * width
            for cell in row:
                line[column_of(cell.ref) - 1] = cell
            table.append(line)
        return table


@dataclass
class Workbook:
    sheets: list[Sheet]
    names: list[str]  # the files in the zip, in order
    filters: list[str] = field(default_factory=list)  # the hidden names that keep the filters
    parts: dict[str, str] = field(default_factory=dict)

    def sheet(self, name: str) -> Sheet:
        return next(sheet for sheet in self.sheets if sheet.name == name)


def column_of(ref: str) -> int:
    number = 0
    for char in ref:
        if not char.isalpha():
            break
        number = number * 26 + ord(char) - 64
    return number


def read(data: bytes) -> Workbook:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        parts = {name: archive.read(name).decode("utf-8") for name in names}
    for name, text in parts.items():
        ET.fromstring(text)  # (every part is well-formed XML)
    workbook = ET.fromstring(parts["xl/workbook.xml"])
    rels = {rel.get("Id"): rel.get("Target") for rel in ET.fromstring(parts["xl/_rels/workbook.xml.rels"])}
    styles = ET.fromstring(parts["xl/styles.xml"])
    codes = dict(BUILT_IN)
    for fmt in styles.iter(f"{M}numFmt"):
        codes[int(fmt.get("numFmtId"))] = fmt.get("formatCode")
    fonts = [font.find(f"{M}b") is not None for font in styles.find(f"{M}fonts")]
    xfs = [(codes.get(int(xf.get("numFmtId")), "?"), fonts[int(xf.get("fontId"))]) for xf in styles.find(f"{M}cellXfs")]
    sheets = []
    for sheet in workbook.find(f"{M}sheets"):
        root = ET.fromstring(parts["xl/" + rels[sheet.get(f"{R}id")]])
        found = Sheet(sheet.get("name"), xml=parts["xl/" + rels[sheet.get(f"{R}id")]])
        pane = root.find(f"{M}sheetViews/{M}sheetView/{M}pane")
        found.freeze = pane.get("topLeftCell") if pane is not None and pane.get("state") == "frozen" else None
        found.split = int(pane.get("ySplit")) if pane is not None and pane.get("state") == "frozen" else 0
        found.selected = root.find(f"{M}sheetViews/{M}sheetView").get("tabSelected") == "1"
        box = root.find(f"{M}autoFilter")
        found.filter = box.get("ref") if box is not None else None
        found.widths = [float(col.get("width")) for col in root.find(f"{M}cols")]
        for row in root.find(f"{M}sheetData"):
            cells = []
            for cell in row:
                style = int(cell.get("s", 0))
                code, bold = xfs[style]
                inline = cell.get("t") == "inlineStr"
                if inline:
                    value = "".join(text.text or "" for text in cell.iter(f"{M}t"))
                else:
                    raw = cell.find(f"{M}v").text
                    value = int(raw) if raw.lstrip("-").isdigit() else float(raw)
                cells.append(Cell(cell.get("r"), value, code, bold, inline, cell.find(f"{M}f") is not None))
            found.rows.append(cells)
        sheets.append(found)
    filters = [(name.text or "") for name in workbook.iter(f"{M}definedName")]
    return Workbook(sheets, names, filters, parts)
