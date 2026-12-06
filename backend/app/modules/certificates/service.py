import hashlib
import logging
import os
import tempfile
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path

import qrcode
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import now_tr
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.images import URL_PREFIX, images_root
from app.core.pagination import PageParams, paginate_rows
from app.modules.auth.models import Student, User
from app.modules.certificates import repository as repo
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import Club
from app.modules.events.models import Event

log = logging.getLogger("uniclubs.certificates")
FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
BORDO = (0.45, 0.07, 0.15)


def _fonts() -> None:
    if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("DejaVu", str(FONTS / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONTS / "DejaVuSans-Bold.ttf")))


def issue_one(db: Session, e: Event, student_id: int) -> bool:
    if repo.exists(db, student_id, e.id):
        return False
    try:
        with db.begin_nested():
            db.add(Certificate(student_id=student_id, event_id=e.id))
    except IntegrityError:
        return False
    return True


def issue_for_event(db: Session, e: Event) -> int:
    return sum(issue_one(db, e, sid) for sid in repo.attended_student_ids(db, e.id))


def revoke_one(db: Session, e: Event, student_id: int) -> None:
    c = repo.get_for(db, student_id, e.id)
    if c:
        _drop_pdfs(c.code)
        db.delete(c)


def _pdf_dir() -> Path:
    return Path(get_settings().MEDIA_DIR) / "certificates"


def _drop_pdfs(code: str, keep: Path | None = None, *, tmp: bool = False) -> None:
    """`code`a ait PDF'leri siler (`keep` hariç). Eşzamanlı silmeye dayanıklıdır: dosya araya
    başka bir istekle silinmişse hata verilmez. `tmp=True` yarım kalmış `.tmp` artıklarını da
    siler (yalnızca hesap kapatma temizliği; yazan bir istekle çakışmamak için normal yolda yok)."""
    # `-` ayırıcısı: DEMO-1 kodu DEMO-10'un dosyalarını eşlemesin
    patterns = [f"{code}-*.pdf", *([f"{code}-*.tmp"] if tmp else [])]
    for pattern in patterns:
        for f in _pdf_dir().glob(pattern):
            if f != keep:
                try:
                    f.unlink(missing_ok=True)
                except OSError:
                    log.warning("Sertifika dosyası silinemedi: %s", f)


def purge_stale_tmp(max_age_seconds: int = 3600) -> int:
    """Çöken bir işlemden kalan eski `.tmp` dosyalarını siler (cli.prune_notifications)."""
    n = 0
    cutoff = time.time() - max_age_seconds
    for f in _pdf_dir().glob("*.tmp"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
                n += 1
        except OSError:
            continue
    return n


TEMPLATE_VERSION = "1"  # yazı tipi/yerleşim değişince artırılır: eski PDF'ler yeniden üretilir


def _logo_path(url: str | None) -> Path | None:
    if not url or not url.startswith(URL_PREFIX + "/"):
        return None
    root = images_root().resolve()
    path = (root / url[len(URL_PREFIX) + 1 :]).resolve()
    return path if root in path.parents and path.is_file() else None


def _logo_state(url: str | None) -> str:
    """Logo dosyasının sürümü (boyut+değişim zamanı): dosya değişir ya da sonradan yerine konursa
    parmak izi değişir (D-020)."""
    path = _logo_path(url)
    if path is None:
        return "yok"
    try:
        st = path.stat()
    except OSError:
        return "yok"
    return f"{st.st_size}:{st.st_mtime_ns}"


def _fingerprint(student: Student, e: Event, club: Club) -> str:
    """PDF'e basılan her şeyin özeti: ad, etkinlik, tarih, kulüp veya logo değişirse PDF yeniden
    üretilir (eski adla kalmış sertifika dağıtılmaz)."""
    raw = "|".join(
        [
            student.full_name,
            e.title,
            e.event_date.isoformat(),
            club.name,
            club.logo or "",
            _logo_state(club.logo),
            TEMPLATE_VERSION,
            get_settings().FRONTEND_URL,
        ]
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def purge_student_pdfs(db: Session, student_id: int) -> None:
    """KVKK: hesap kapanınca diskteki adlı PDF'ler silinir; istenirse adsız yeniden üretilir."""
    for code in repo.codes_of_student(db, student_id):
        _drop_pdfs(code, tmp=True)


def _logo_reader(url: str | None) -> ImageReader | None:
    """Kulüp logosu (yalnızca kendi media/images klasörümüzden); okunamazsa logosuz basılır."""
    path = _logo_path(url)
    if path is None:
        return None
    try:
        return ImageReader(str(path))
    except Exception:  # noqa: BLE001 — bozuk dosya sertifikayı engellemesin
        return None


MAX_TEXT_W = 640  # yatay A4'te kenarlıklar ve QR alanı dışında kalan yazı genişliği


def _centered(
    pdf: canvas.Canvas,
    text: str,
    font: str,
    size: float,
    x: float,
    y: float,
    max_w: float,
    min_size: float,
    max_lines: int = 2,
) -> float:
    """Metni ortalar; sığmazsa küçültür, sonra en fazla `max_lines` satıra böler.

    Hiçbir boyutta sığmazsa son satır üç noktayla kısaltılır. Son satırın taban çizgisini döner.
    """
    s = size
    lines = simpleSplit(text, font, s, max_w)
    while len(lines) > max_lines and s > min_size:
        s = max(min_size, s - 1)
        lines = simpleSplit(text, font, s, max_w)
    cut = len(lines) > max_lines
    lines = lines[:max_lines]
    for i, line in enumerate(lines):  # boşluksuz çok uzun kelime de sığdırılır
        last = cut and i == len(lines) - 1
        if last or pdf.stringWidth(line, font, s) > max_w:
            while line and pdf.stringWidth(line + "…", font, s) > max_w:
                line = line[:-1]
            lines[i] = line.rstrip() + "…"
    pdf.setFont(font, s)
    for i, line in enumerate(lines):
        pdf.drawCentredString(x, y - i * s * 1.2, line)
    return y - (len(lines) - 1) * s * 1.2


def _render(c: Certificate, student: Student, e: Event, club: Club) -> bytes:
    _fonts()
    buf = BytesIO()
    w, h = landscape(A4)
    pdf = canvas.Canvas(buf, pagesize=(w, h))
    pdf.setStrokeColorRGB(*BORDO)
    pdf.setLineWidth(6)
    pdf.rect(25, 25, w - 50, h - 50)
    pdf.setFillColorRGB(*BORDO)
    logo = _logo_reader(club.logo)
    if logo:  # Ek A Q4: logo var, imza yok
        pdf.drawImage(logo, 60, h - 150, 90, 90, preserveAspectRatio=True, mask="auto")
    pdf.setFont("DejaVu-Bold", 34)
    pdf.drawCentredString(w / 2, h - 120, "KATILIM SERTİFİKASI")
    pdf.setFillColorRGB(0.1, 0.1, 0.1)
    pdf.setFont("DejaVu", 15)
    pdf.drawCentredString(
        w / 2, h - 185, "Bu belge, aşağıdaki kişinin etkinliğe katıldığını belgeler"
    )
    # uzun ad/başlık sayfadan taşmaz: önce yazı küçülür, gerekirse ikinci satıra geçer
    y = _centered(pdf, student.full_name, "DejaVu-Bold", 30, w / 2, h - 245, MAX_TEXT_W, 16)
    y = _centered(pdf, e.title, "DejaVu", 18, w / 2, y - 40, MAX_TEXT_W, 11)
    date = e.event_date.strftime("%d.%m.%Y")
    _centered(pdf, f"{club.name} · {date}", "DejaVu", 14, w / 2, y - 30, MAX_TEXT_W, 9, 1)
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


def _write_atomic(path: Path, data: bytes) -> None:
    """Aynı dizinde BENZERSİZ geçici dosyaya yazıp `os.replace` ile yerine koyar: eşzamanlı iki
    indirme aynı `.tmp` dosyasını ezmez, okuyan yarım dosya görmez."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f"{path.stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        _replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _replace(tmp_name: str, path: Path, attempts: int = 10) -> None:
    """Windows'ta hedef o an başka bir istekçe açık veya yerine konuyorsa `os.replace`
    PermissionError verir (POSIX'te vermez). Kısa aralıklarla yeniden denenir. Dosya adı
    içerik parmak izini taşıdığı için hedef hâlâ kilitliyken var olan kopya aynı içeriktir:
    geçici dosya bırakılır, mevcut kopya kullanılır."""
    for attempt in range(attempts):
        try:
            os.replace(tmp_name, path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                if path.exists():
                    Path(tmp_name).unlink(missing_ok=True)
                    return
                raise
            time.sleep(0.01 * (attempt + 1))


def get_pdf(db: Session, user: User, code: str) -> bytes:
    c = repo.by_code(db, code)
    if not c:
        raise AppError(404, "not_found", "Sertifika bulunamadı")
    st = repo.owner_of(db, c)
    if user.role != "admin" and st.user_id != user.id:
        raise AppError(403, "forbidden", "Bu sertifika size ait değil")
    student, e, club = repo.render_context(db, c)
    path = _pdf_dir() / f"{code}-{_fingerprint(student, e, club)}.pdf"
    try:
        return path.read_bytes()  # içerik değişmedikçe statik dosya
    except (FileNotFoundError, PermissionError):
        # ilk indirme, eşzamanlı temizlik ya da (Windows) o an yerine konan dosya: yeniden üretilir
        pass
    data = _render(c, student, e, club)
    if club.logo and _logo_reader(club.logo) is None:
        # Logo geçici okunamıyor (Windows kilidi/antivirüs) ya da henüz yok: logosuz PDF
        # önbelleğe YAZILMAZ; sonraki indirme logoyla yeniden üretilir (D-020).
        return data
    _write_atomic(path, data)
    _drop_pdfs(code, keep=path)  # eski içerikli kopyalar kalmaz
    return data  # yazılan baytlar doğrudan döner: araya giren silme okuma hatasına yol açmaz


def my_certificates(db: Session, user: User, p: PageParams) -> tuple[list[dict], int]:
    st = repo.student_of_user(db, user.id)
    if not st:
        return [], 0
    rows, total = paginate_rows(db, repo.mine_stmt(st.id), p)
    items = [
        {
            "code": c.code,
            "event_title": e.title,
            "event_date": e.event_date,
            "download_url": f"/api/v1/certificates/{c.code}/pdf",
        }
        for c, e in rows
    ]
    return items, total


def verify(db: Session, code: str) -> dict:
    row = repo.verify_row(db, code)
    # R4-X-004: henüz başlamamış etkinliğin sertifikası geçerli sayılmaz (gerçekleşmemiş katılım)
    if not row or datetime.combine(row[2], row[3]) > now_tr():
        raise AppError(404, "not_found", "Sertifika bulunamadı")
    return {"valid": True, "full_name": row[0], "event_title": row[1], "event_date": row[2]}
