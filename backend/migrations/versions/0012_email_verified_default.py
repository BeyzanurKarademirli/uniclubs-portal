"""users.email_verified_at için veritabanı varsayılanı (R4-X-012).

Kayıt dışı yollarla (ham SQL, Core `insert(users)`, elle veri aktarımı) eklenen hesap doğrulanmış
sayılır; ORM varsayılanı (`default=utcnow`) yalnız ORM eklemelerini kapsıyordu. Kayıt ucu hesabı
ekledikten SONRA `email_verified_at = NULL` yazdığı için doğrulama akışı etkilenmez.

- PostgreSQL: `ALTER COLUMN ... SET DEFAULT (now() AT TIME ZONE 'utc')` (UTC-naive kuralı, D-033).
- SQLite: sütun varsayılanı tablo yeniden kurulmadan değişmez; tabloyu yeniden kurmak `users`'a
  bağlı CASCADE'leri tetikleyebilirdi. Aynı etki bir INSERT tetikleyicisiyle sağlanır (yalnız
  değer verilmemiş/NULL eklemede). Yeni kurulumlarda (`create_all`) sütun varsayılanı zaten var.

Veri değişmez; geri alma kayıpsızdır (yalnız varsayılan/tetikleyici kalkar).

Revision ID: 0012
Revises: 0011
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

TRIGGER = "trg_users_email_verified_default"


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        op.execute(
            f"CREATE TRIGGER IF NOT EXISTS {TRIGGER} AFTER INSERT ON users "
            "FOR EACH ROW WHEN NEW.email_verified_at IS NULL BEGIN "
            "UPDATE users SET email_verified_at = CURRENT_TIMESTAMP WHERE id = NEW.id; END"
        )
    else:
        op.execute(
            "ALTER TABLE users ALTER COLUMN email_verified_at "
            "SET DEFAULT (now() AT TIME ZONE 'utc')"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        op.execute(f"DROP TRIGGER IF EXISTS {TRIGGER}")
    else:
        op.execute("ALTER TABLE users ALTER COLUMN email_verified_at DROP DEFAULT")
