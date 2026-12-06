"""Görsel yükleme (TM10): Pillow ile doğrulama, tür/boyut/piksel sınırı, yeniden kodlama.

- Dosya boyutu ≤ 5 MB, çözünürlük ≤ 40 megapiksel (açma bombası); bozuk, kesik ya da
  desteklenmeyen dosya 422 `invalid_image` (500 değil).
- EXIF yönü uygulanır (telefon fotoğrafı yan çıkmaz), sonra yeniden kodlanır: EXIF ve gömülü veri
  atılır.
- Animasyonlu WEBP/APNG yalnızca İLK KAREYE indirgenir (bilinçli; GIF zaten kabul edilmez).
- Çözme/yeniden kodlama CPU işidir: yükleme uç noktaları `def` (iş parçacığı havuzu) olmalıdır;
  `async def` + senkron Session olay döngüsünü bloklar (tests/test_event_loop_safety.py denetler).
- Eski dosya silme işlemi DB commit'inden SONRA yapılır (`schedule_delete`): commit başarısız olursa
  kayıt eski görseli göstermeye devam eder, dosya kaybolmaz.
"""

import contextlib
import logging
import uuid
from io import BytesIO
from pathlib import Path

from fastapi import UploadFile
from PIL import Image, ImageOps
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError

log = logging.getLogger("uniclubs.images")

MAX_BYTES = 5 * 1024 * 1024
MAX_SIDE = 1600
MAX_PIXELS = 40_000_000
Image.MAX_IMAGE_PIXELS = (
    MAX_PIXELS  # Pillow'un açma bombası denetimi (2x'te hata); 1x'i aşağıda reddederiz
)
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
URL_PREFIX = "/media/images"
_INVALID = AppError(422, "invalid_image", "Geçerli bir görsel yükleyin")


def images_root() -> Path:
    root = Path(get_settings().MEDIA_DIR) / "images"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _process(data: bytes, subdir: str) -> str:
    """Çöz, yönü uygula, küçült, yeniden kodla, diske yaz (iş parçacığında çalışır)."""
    try:
        img: Image.Image = Image.open(BytesIO(data))
        fmt = "JPEG" if img.format == "MPO" else img.format  # MPO: çok kareli JPEG (telefonlar)
        if fmt not in FORMATS:
            raise AppError(422, "invalid_image", "Yalnızca JPEG, PNG veya WEBP kabul edilir")
        if img.width * img.height > MAX_PIXELS:
            raise AppError(
                422, "image_too_large", "Görsel çözünürlüğü en fazla 40 megapiksel olabilir"
            )
        img.load()  # kesik/bozuk veri burada patlar; animasyonda yalnızca ilk kare
        img = ImageOps.exif_transpose(img)
        img.thumbnail((MAX_SIDE, MAX_SIDE))
        if fmt == "JPEG" and img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        name = f"{uuid.uuid4().hex}.{FORMATS[fmt]}"
        folder = images_root() / subdir
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        try:
            img.save(target, format=fmt)  # yeniden kodlama: EXIF ve gömülü veri temizlenir
        except Exception:
            with contextlib.suppress(OSError):  # Windows'ta kilitli dosya asıl hatayı gizlemesin
                target.unlink(missing_ok=True)  # yarım dosya kalmasın
            raise
    except AppError:
        raise
    except Exception:  # noqa: BLE001 — bozuk dosya (OSError, ValueError, bomba, zlib...) 422'dir
        raise _INVALID from None
    return f"{URL_PREFIX}/{subdir}/{name}"


def save_image(file: UploadFile, subdir: str) -> str:
    """Senkron: uç noktalar `def` olduğundan Starlette iş parçacığı havuzunda çalışır; Pillow,
    disk ve (çağıran tarafta) DB işi olay döngüsünü bloklamaz (D-003)."""
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise AppError(413, "image_too_large", "Görsel en fazla 5 MB olabilir")
    return _process(data, subdir)


def delete_image(url: str | None) -> None:
    """Yalnızca kendi görsel klasörümüzdeki dosyayı siler (yol kaçışı engellenir).

    Kök ve hedef aynı biçimde (mutlak, sembolik bağlar çözülmüş) karşılaştırılır; aksi halde
    göreli MEDIA_DIR'de eski görsel hiç silinmez.
    """
    if url and url.startswith(URL_PREFIX + "/"):
        root = images_root().resolve()
        path = (root / url[len(URL_PREFIX) + 1 :]).resolve()
        if root in path.parents:
            path.unlink(missing_ok=True)


# ---------- commit sonrası silme (#37) ----------
_PENDING = "pending_image_deletes"


def schedule_delete(db: Session, *urls: str | None) -> None:
    """Dosyaları işlem COMMIT olduktan sonra siler; rollback'te silmez."""
    pending = db.info.setdefault(_PENDING, [])
    pending.extend(u for u in urls if u)


def attach_image(db: Session, obj, attr: str, url: str) -> None:
    """Yeni görseli kayda bağlar ve commit eder; eski dosya commit sonrası silinir. Commit
    başarısız olursa yeni (sahipsiz) dosya silinir."""
    old = getattr(obj, attr)
    setattr(obj, attr, url)
    schedule_delete(db, old)
    try:
        db.commit()
    except Exception:
        db.rollback()
        with contextlib.suppress(
            OSError
        ):  # temizlik hatası (Windows kilidi) özgün hatayı gizlemesin
            delete_image(url)
        raise


@event.listens_for(Session, "after_commit")
def _delete_after_commit(session: Session) -> None:
    for url in session.info.pop(_PENDING, []):
        try:
            delete_image(url)
        except OSError:
            log.exception("Görsel silinemedi: %s", url)


@event.listens_for(Session, "after_rollback")
def _drop_pending_deletes(session: Session) -> None:
    session.info.pop(_PENDING, None)
