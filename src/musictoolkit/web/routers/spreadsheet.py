"""The library as a spreadsheet, over HTTP: how much there is and what the tables hold, and the download of the whole library as an Excel workbook or of one table as a CSV file.

A download is made when it is asked for (from what the library holds then) into a temporary file, which is sent and then removed; nothing is kept and nothing in the library is changed."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from musictoolkit.spreadsheet import library
from musictoolkit.web.context import AppContext, get_ctx

router = APIRouter(prefix="/api/tools/spreadsheet")

Kind = Literal["workbook", "albums", "songs", "artists"]
MEDIA = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "csv": "text/csv"}  # (a text type is sent with its charset, utf-8)


@router.get("/info")
def info(where: bool = True, ctx: AppContext = Depends(get_ctx)) -> dict:
    """How many songs, albums and artists there are, and for each table what it is called, how many rows it has and what its columns are (`where` says whether the folder and file name are among them)."""
    with ctx.db() as conn:
        figures = library.counts(conn)
        sheets = [
            {"file": table.name.lower(), "name": table.name, "rows": table.total, "columns": [column.title for column in table.columns]}
            for table in library.tables(conn, where)
        ]
    return {**figures, "sheets": sheets}


@router.get("/download")
def download(file: Kind = "workbook", where: bool = True, ctx: AppContext = Depends(get_ctx)) -> FileResponse:
    """The library as a workbook (an Excel file with a sheet for the albums, one for the songs and one for the artists) or one of those as a CSV file. `where` leaves the folder and the name of each file in, or out."""
    handle, path = tempfile.mkstemp(prefix="mtk-library-", suffix=f".{library.FILES[file]}")
    try:
        with os.fdopen(handle, "wb") as out, ctx.db() as conn:
            if file == "workbook":
                library.write_workbook(out, conn, where)
            else:
                library.write_csv(out, next(table for table in library.tables(conn, where) if table.name.lower() == file))
    except BaseException:
        os.unlink(path)
        raise
    return FileResponse(
        path, media_type=MEDIA[library.FILES[file]], filename=library.file_name(file, dt.date.today()), headers={"Cache-Control": "no-store"}, background=BackgroundTask(os.unlink, path)
    )
