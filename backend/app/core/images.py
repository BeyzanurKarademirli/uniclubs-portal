"""Görsel yükleme (TM10): Pillow ile doğrulama, tür/boyut sınırı, yeniden kodlama."""

import uuid
from io import BytesIO
from pathlib import Path

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from app.core.config import get_settings
from app.core.errors import AppError

MAX_BYTES = 5 * 1024 * 1024
MAX_SIDE = 1600
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
URL_PREFIX = "/media/images"


def images_root() -> Path:
    root = Path(get_settings().MEDIA_DIR) / "images"
    root.mkdir(parents=True, exist_ok=True)
    return root


async def save_image(file: UploadFile, subdir: str) -> str:
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise AppError(413, "image_too_large", "Görsel en fazla 5 MB olabilir")
    try:
        img: Image.Image = Image.open(BytesIO(data))
        fmt = img.format
        img.verify()
        img = Image.open(BytesIO(data))  # verify sonrası yeniden aç
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise AppError(422, "invalid_image", "Geçerli bir görsel yükleyin") from None
    if fmt not in FORMATS:
        raise AppError(422, "invalid_image", "Yalnızca JPEG, PNG veya WEBP kabul edilir")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    if fmt == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    name = f"{uuid.uuid4().hex}.{FORMATS[fmt]}"
    folder = images_root() / subdir
    folder.mkdir(parents=True, exist_ok=True)
    img.save(folder / name, format=fmt)  # yeniden kodlama: EXIF ve gömülü veri temizlenir
    return f"{URL_PREFIX}/{subdir}/{name}"


def delete_image(url: str | None) -> None:
    if url and url.startswith(URL_PREFIX + "/"):
        path = images_root() / url[len(URL_PREFIX) + 1 :]
        if images_root() in path.resolve().parents:
            path.unlink(missing_ok=True)
