import os
from io import BytesIO
from pathlib import Path

import qrcode
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.modules.auth.models import Student, User
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRegistration

FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
BORDO = (0.45, 0.07, 0.15)


def _fonts() -> None:
    if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("DejaVu", str(FONTS / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONTS / "DejaVuSans-Bold.ttf")))


def _exists(db: Session, student_id: int, event_id: int) -> bool:
    return bool(
        db.scalar(
            select(Certificate.id).where(
                Certificate.student_id == student_id, Certificate.event_id == event_id
            )
        )
    )


def issue_one(db: Session, e: Event, student_id: int) -> bool:
    if _exists(db, student_id, e.id):
        return False
    try:
        with db.begin_nested():
            db.add(Certificate(student_id=student_id, event_id=e.id))
    except IntegrityError:
        return False
    return True


def issue_for_event(db: Session, e: Event) -> int:
    ids = db.scalars(
        select(EventRegistration.student_id).where(
            EventRegistration.event_id == e.id,
            EventRegistration.status == "registered",
            EventRegistration.attended.is_(True),
        )
    ).all()
    return sum(issue_one(db, e, sid) for sid in ids)


def revoke_one(db: Session, e: Event, student_id: int) -> None:
    c = db.scalar(
        select(Certificate).where(
            Certificate.student_id == student_id, Certificate.event_id == e.id
        )
    )
    if c:
        _pdf_path(c.code).unlink(missing_ok=True)
        db.delete(c)


def _pdf_path(code: str) -> Path:
    return Path(get_settings().MEDIA_DIR) / "certificates" / f"{code}.pdf"


def _render(c: Certificate, student: Student, e: Event, club: Club) -> bytes:
    _fonts()
    buf = BytesIO()
    w, h = landscape(A4)
    pdf = canvas.Canvas(buf, pagesize=(w, h))
    pdf.setStrokeColorRGB(*BORDO)
    pdf.setLineWidth(6)
    pdf.rect(25, 25, w - 50, h - 50)
    pdf.setFillColorRGB(*BORDO)
    pdf.setFont("DejaVu-Bold", 34)
    pdf.drawCentredString(w / 2, h - 120, "KATILIM SERTİFİKASI")
    pdf.setFillColorRGB(0.1, 0.1, 0.1)
    pdf.setFont("DejaVu", 15)
    pdf.drawCentredString(
        w / 2, h - 185, "Bu belge, aşağıdaki kişinin etkinliğe katıldığını belgeler"
    )
    pdf.setFont("DejaVu-Bold", 30)
    pdf.drawCentredString(w / 2, h - 245, student.full_name)
    pdf.setFont("DejaVu", 18)
    pdf.drawCentredString(w / 2, h - 295, e.title)
    pdf.setFont("DejaVu", 14)
    pdf.drawCentredString(w / 2, h - 325, f"{club.name} · {e.event_date.strftime('%d.%m.%Y')}")
    url = f"{get_settings().FRONTEND_URL.rstrip('/')}/certificates/verify/{c.code}"
    qr = BytesIO()
    qrcode.make(url).save(qr, format="PNG")
    qr.seek(0)
    pdf.drawImage(ImageReader(qr), w - 170, 50, 100, 100)
    pdf.setFont("DejaVu", 9)
    pdf.drawString(60, 60, f"Doğrulama kodu: {c.code}")
    pdf.drawString(60, 46, url)
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


def get_pdf(db: Session, user: User, code: str) -> bytes:
    c = db.scalar(select(Certificate).where(Certificate.code == code))
    if not c:
        raise AppError(404, "not_found", "Sertifika bulunamadı")
    st = db.get_one(Student, c.student_id)
    if user.role != "admin" and st.user_id != user.id:
        raise AppError(403, "forbidden", "Bu sertifika size ait değil")
    path = _pdf_path(code)
    if not path.exists():  # ilk indirmede üretilir, sonra statik dosya
        e = db.get_one(Event, c.event_id)
        data = _render(c, st, e, db.get_one(Club, e.club_id))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    return path.read_bytes()


def my_certificates(db: Session, user: User):
    st = db.scalar(select(Student).where(Student.user_id == user.id))
    if not st:
        return []
    rows = db.execute(
        select(Certificate, Event)
        .join(Event, Event.id == Certificate.event_id)
        .where(Certificate.student_id == st.id)
        .order_by(Certificate.issued_at.desc())
    ).all()
    return [
        {
            "code": c.code,
            "event_title": e.title,
            "event_date": e.event_date,
            "download_url": f"/api/v1/certificates/{c.code}/pdf",
        }
        for c, e in rows
    ]


def verify(db: Session, code: str) -> dict:
    row = db.execute(
        select(Student.full_name, Event.title, Event.event_date)
        .select_from(Certificate)
        .join(Student, Student.id == Certificate.student_id)
        .join(Event, Event.id == Certificate.event_id)
        .where(Certificate.code == code)
    ).first()
    if not row:
        raise AppError(404, "not_found", "Sertifika bulunamadı")
    return {"valid": True, "full_name": row[0], "event_title": row[1], "event_date": row[2]}
