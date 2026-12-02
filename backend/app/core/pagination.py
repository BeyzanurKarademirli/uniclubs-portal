"""Liste uç noktaları için ortak sayfalama (doküman §12: page, size)."""

from typing import Annotated, Any, Generic, TypeVar

from fastapi import Depends, Query
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.database import count

MAX_SIZE = 100
MAX_PAGE = 100_000  # aşırı büyük OFFSET'i ve taşmayı önler
T = TypeVar("T")
# herhangi sayıda sütun seçen sorgu (SQLAlchemy 2.1 değişken uzunluklu Select tipi)
AnySelect = Select[*tuple[Any, ...]]


class PageParams(BaseModel):
    page: int = 1
    size: int = 20

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


def page_params(
    page: int = Query(1, ge=1, le=MAX_PAGE),
    size: int = Query(20, ge=1, le=MAX_SIZE),
) -> PageParams:
    return PageParams(page=page, size=size)


Paging = Annotated[PageParams, Depends(page_params)]


class Page(BaseModel, Generic[T]):  # 3.11 uyumlu (PEP 695 değil)
    items: list[T]
    total: int
    page: int
    size: int


def total_of(db: Session, stmt: AnySelect) -> int:
    """Sıralama ve sayfalama uygulanmamış sorgunun toplam satır sayısı."""
    return count(db, select(func.count()).select_from(stmt.order_by(None).subquery()))


def paginate_rows(db: Session, stmt: AnySelect, p: PageParams) -> tuple[list[Any], int]:
    """(satırlar, toplam): `stmt` sıralanmış olmalı; satırlar Row nesneleridir."""
    total = total_of(db, stmt)
    rows = db.execute(stmt.offset(p.offset).limit(p.size)).all()
    return list(rows), total


def paginate_scalars(db: Session, stmt: AnySelect, p: PageParams) -> tuple[list[Any], int]:
    """(nesneler, toplam): tek varlık seçen sorgular için."""
    total = total_of(db, stmt)
    rows = db.scalars(stmt.offset(p.offset).limit(p.size)).all()
    return list(rows), total
