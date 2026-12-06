"""Türkçe büyük/küçük harf duyarsız arama (D-009).

`lower()` SQLite'ta yalnız ASCII'yi, PostgreSQL'de ise veritabanı yerel ayarına göre (C
yerelinde ASCII) katlar; Python'un `lower()`'ı da "I" -> "i", "İ" -> "i̇" üretir. Üç ayrı davranış
yerine tek bir katlama tablosu kullanılır: hem sorgu metni (Python) hem sütun (SQLite'ta kayıtlı
`uc_fold` işlevi, PostgreSQL'de `translate`) AYNI tabloyla katlanır; böylece iki veritabanında
aynı sonuç çıkar. i/İ/ı/I aynı harfe, diğer büyük harfler (Ş, Ğ, Ü, Ö, Ç, Latin-1) küçüklerine iner.
Aksan silinmez: "sık" ile "şık" ayrı kalır.
"""

from typing import Any

from sqlalchemy import String
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import ColumnElement, FunctionElement

_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" "ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖØÙÚÛÜÝÞ" "ĞŞİ" "ı"
_LOWER = "abcdefghijklmnopqrstuvwxyz" "àáâãäåæçèéêëìíîïðñòóôõöøùúûüýþ" "ğşi" "i"
# "I" ve "İ" -> "i" (Türkçe "ı"ya değil): noktalı/noktasız i aynı harf sayılır
_TABLE = {ord(u): lo for u, lo in zip(_UPPER, _LOWER, strict=True)}
_TABLE[ord("I")] = "i"

SQLITE_FUNCTION = "uc_fold"


def fold(text: str) -> str:
    """Arama metnini katlar (sütun tarafıyla birebir aynı tablo)."""
    return text.translate(_TABLE)


class fold_text(FunctionElement[str]):  # noqa: N801 — SQL işlevi gibi kullanılır
    """Sütun ifadesini `fold` ile aynı biçimde katlar: `fold_text(Club.name)`."""

    type = String()
    inherit_cache = True
    name = "fold_text"

    def __init__(self, expr: Any) -> None:
        super().__init__(expr)


def _pg_translate_args() -> tuple[str, str]:
    # PostgreSQL `translate` karakter karakter eşler; aynı konumdaki karakterler birbirine döner.
    src = "".join(chr(k) for k in _TABLE)
    dst = "".join(_TABLE.values())
    return src.replace("'", "''"), dst.replace("'", "''")


@compiles(fold_text, "postgresql")
def _pg(element: fold_text, compiler: Any, **kw: Any) -> str:
    src, dst = _pg_translate_args()
    return f"translate({compiler.process(element.clauses, **kw)}, '{src}', '{dst}')"


@compiles(fold_text, "sqlite")
def _sqlite(element: fold_text, compiler: Any, **kw: Any) -> str:
    return f"{SQLITE_FUNCTION}({compiler.process(element.clauses, **kw)})"


@compiles(fold_text)
def _default(element: fold_text, compiler: Any, **kw: Any) -> str:
    return f"lower({compiler.process(element.clauses, **kw)})"


def contains_folded(column: Any, query: str) -> ColumnElement[bool]:
    """`column` katlanmış hâliyle `query`yi (katlanmış) içeriyor mu; %, _ joker değildir."""
    return fold_text(column).contains(fold(query), autoescape=True)


def register_sqlite(dbapi_connection: Any) -> None:
    dbapi_connection.create_function(
        SQLITE_FUNCTION, 1, lambda v: None if v is None else fold(v), deterministic=True
    )
