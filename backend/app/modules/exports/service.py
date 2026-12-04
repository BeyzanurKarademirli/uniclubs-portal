import csv
import re
import unicodedata
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from io import BytesIO, StringIO

from openpyxl import Workbook
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.modules.auth.models import User
from app.modules.exports.repository import CellValue, rows_for_club
from app.modules.exports.schemas import ExportFormat, ExportKind
from app.modules.memberships.service import authorize_club

_EVENT_HEADERS = ("Etkinlik ID", "Etkinlik", "Etkinlik Tarihi", "Ad Soyad")
_HEADERS: dict[ExportKind, tuple[str, ...]] = {
    "members": ("Ad Soyad", "Bölüm", "Üyelik Zamanı (UTC)"),
    "registrations": (*_EVENT_HEADERS, "Kayıt Zamanı (UTC)"),
    "attendance": (*_EVENT_HEADERS, "Yoklama Zamanı (UTC)"),
}
_SHEETS = {"members": "Üyeler", "registrations": "Kayıtlar", "attendance": "Yoklama"}
_INVALID_XML = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_CSV_LEADING = re.compile(r"^[\s\x7f\u200b-\u200f\u202a-\u202e\u2060\ufeff]+")


def _plain(value: CellValue) -> str | int | None:
    if isinstance(value, datetime):
        return value.isoformat() + "Z"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return _INVALID_XML.sub("", value)
    return value


def _csv_cell(value: CellValue) -> str | int | None:
    plain = _plain(value)
    if isinstance(plain, str):
        trimmed = _CSV_LEADING.sub("", unicodedata.normalize("NFKC", plain))
        if plain.startswith(("\t", "\r", "\n")) or trimmed.startswith(("=", "+", "-", "@")):
            return "'" + plain
    return plain


def _csv(headers: Sequence[str], rows: Iterable[Sequence[CellValue]]) -> bytes:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    writer.writerow(headers)
    writer.writerows([_csv_cell(value) for value in row] for row in rows)
    return buffer.getvalue().encode("utf-8-sig")


def _xlsx(title: str, headers: Sequence[str], rows: Iterable[Sequence[CellValue]]) -> bytes:
    workbook = Workbook()
    try:
        sheet = workbook.active
        sheet.title = title
        sheet.freeze_panes = "A2"
        sheet.append(headers)
        for row_index, row in enumerate(rows, start=2):
            for column_index, value in enumerate(row, start=1):
                cell = sheet.cell(row=row_index, column=column_index, value=_plain(value))
                if isinstance(cell.value, str):
                    # Excel formül ve hata önekleri dahil her metni dize olarak kaydeder.
                    cell.data_type = "s"
        with BytesIO() as buffer:
            workbook.save(buffer)
            return buffer.getvalue()
    finally:
        workbook.close()


def export_club(
    db: Session,
    user: User,
    club_id: int,
    kind: ExportKind,
    file_format: ExportFormat,
    date_from: date | None,
    date_to: date | None,
) -> bytes:
    authorize_club(db, user, club_id)
    if date_from and date_to and date_from > date_to:
        raise AppError(
            422,
            "validation_error",
            "Başlangıç tarihi bitiş tarihinden sonra olamaz",
            [{"loc": ["query", "date_to"], "msg": "date_from değerinden önce olamaz"}],
        )
    manager_id = None if user.role == "admin" else user.id
    rows = rows_for_club(db, club_id, manager_id, kind, date_from, date_to)
    if file_format == "csv":
        return _csv(_HEADERS[kind], rows)
    return _xlsx(_SHEETS[kind], _HEADERS[kind], rows)
