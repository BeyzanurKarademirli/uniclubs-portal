"""Mesaj kökenini sakla ve eski konuşma bağlantılarında kimlik tekrarını önle.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

KIND_CHECK = (
    "message_kind = 'unknown' "
    "OR (message_kind = 'root' AND parent_id IS NULL) "
    "OR (message_kind = 'reply' AND (parent_id IS NULL OR parent_id <> id))"
)
LINK_PREFIX = "/messages?t="
MAX_MESSAGE_ID = 2**31 - 1


def _notification_id_floor(bind: Connection) -> int:
    """Saklanan geçerli bildirim bağlantılarındaki en büyük konuşma kimliği."""
    urls = bind.execute(
        sa.text("SELECT url FROM notifications WHERE type = 'message_reply' AND url LIKE :prefix"),
        {"prefix": f"{LINK_PREFIX}%"},
    ).scalars()
    floor = 0
    for url in urls:
        if not url.startswith(LINK_PREFIX):
            continue
        value = url[len(LINK_PREFIX) :]
        if value.isascii() and value.isdecimal() and len(value) <= 10:
            identifier = int(value)
            if identifier <= MAX_MESSAGE_ID:
                floor = max(floor, identifier)
    return floor


def _postgres_id_floor(bind: Connection) -> None:
    sequence = bind.scalar(sa.text("SELECT pg_get_serial_sequence('messages', 'id')"))
    if sequence is None:
        raise RuntimeError("Mesaj kimliği dizisi bulunamadı")
    current = bind.scalar(
        sa.text("SELECT pg_sequence_last_value(CAST(:sequence AS regclass))"),
        {"sequence": sequence},
    )
    highest_message = bind.scalar(sa.text("SELECT max(id) FROM messages")) or 0
    floor = max(highest_message, _notification_id_floor(bind))
    # ALTER TABLE kilidi sürerken diziyi yalnızca ileri al.
    if floor > (current or 0):
        bind.execute(
            sa.text("SELECT setval(CAST(:sequence AS regclass), :floor)"),
            {"sequence": sequence, "floor": floor},
        )


def _sqlite_id_floor(bind: Connection) -> int:
    has_sequence = bind.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence'"
    ).scalar()
    if not has_sequence:
        return 0
    return (
        bind.exec_driver_sql("SELECT seq FROM sqlite_sequence WHERE name = 'messages'").scalar()
        or 0
    )


def _raise_sqlite_id_floor(bind: Connection, floor: int) -> None:
    if floor:
        bind.execute(
            sa.text("UPDATE sqlite_sequence SET seq = max(seq, :floor) WHERE name = 'messages'"),
            {"floor": floor},
        )
        bind.execute(
            sa.text(
                "INSERT INTO sqlite_sequence (name, seq) SELECT 'messages', :floor "
                "WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'messages')"
            ),
            {"floor": floor},
        )


def _change_schema(upgrading: bool) -> None:
    with op.batch_alter_table("messages", table_kwargs={"sqlite_autoincrement": True}) as batch:
        if upgrading:
            # parent_id NULL olan geçmiş kayıtlar kök ve ayrılmış yanıtı ayırt etmez.
            batch.add_column(
                sa.Column(
                    "message_kind",
                    sa.Enum("root", "reply", "unknown", native_enum=False),
                    nullable=False,
                    server_default="unknown",
                )
            )
            batch.create_check_constraint("ck_messages_kind_parent", KIND_CHECK)
            batch.create_index("ix_messages_parent_id", ["parent_id"])
        else:
            batch.drop_index("ix_messages_parent_id")
            batch.drop_constraint("ck_messages_kind_parent", type_="check")
            batch.drop_column("message_kind")


def _rebuild_sqlite(upgrading: bool) -> None:
    # Geçici tablo kopyalanırken eski tabloyu silmek kendi üst mesaj bağlarını boşaltabilir.
    # FK ayarını yalnızca bu bağlantıda ve işlem başlamadan değiştir.
    with op.get_context().autocommit_block():
        bind = op.get_bind()
        enforced = bind.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
        bind.exec_driver_sql("PRAGMA foreign_keys=OFF")
        try:
            bind.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                floor = _sqlite_id_floor(bind)
                if upgrading:
                    floor = max(floor, _notification_id_floor(bind))
                _change_schema(upgrading)
                # Downgrade sırasında da daha önce yayımlanmış kimlikleri yeniden verme.
                _raise_sqlite_id_floor(bind, floor)
                if bind.exec_driver_sql("PRAGMA foreign_key_check(messages)").first() is not None:
                    raise RuntimeError("Mesaj yabancı anahtar bütünlüğü doğrulanamadı")
                bind.exec_driver_sql("COMMIT")
            except BaseException:
                bind.exec_driver_sql("ROLLBACK")
                raise
        finally:
            if enforced:
                bind.exec_driver_sql("PRAGMA foreign_keys=ON")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _rebuild_sqlite(upgrading=True)
        return
    _change_schema(upgrading=True)
    if bind.dialect.name == "postgresql":
        _postgres_id_floor(bind)


def downgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        _rebuild_sqlite(upgrading=False)
        return
    _change_schema(upgrading=False)
