"""PATCH gövdesinden değişiklik sözlüğü (tek yer).

İstemci bir alanı açıkça `null` gönderirse, o alan veritabanında boş olamıyorsa yok sayılır;
aksi halde NOT NULL ihlali ya da `None` ile hesaplama 500'e dönüşür. Gerçekten temizlenebilen
alanlar (`nullable`) `null` ile boşaltılabilir.
"""

from pydantic import BaseModel


def changes_of(data: BaseModel, nullable: frozenset[str] = frozenset()) -> dict:
    return {
        k: v
        for k, v in data.model_dump(exclude_unset=True).items()
        if v is not None or k in nullable
    }


def blank_to_none(v: str | None) -> str | None:
    """Öğrenci numarası gibi benzersiz ve isteğe bağlı alanlarda boş metin NULL sayılır;
    yoksa ikinci boş değer benzersizlik kısıtına takılır."""
    if v is None:
        return None
    v = v.strip()
    return v or None
