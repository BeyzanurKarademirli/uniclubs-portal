"""jeton iptali, e-posta+IP giriş kilidi, parola sıfırlama, audit log tetikleyicisi

- users.token_version: çıkış / parola değişimi / hesap kapatmada eski JWT'ler düşer
- login_attempts.ip_address (+ indeks): kilit e-posta + IP çiftine bağlı
- password_reset_tokens: tek kullanımlık, süreli, özetlenmiş parola sıfırlama jetonları
- PostgreSQL: audit_logs için BEFORE UPDATE OR DELETE tetikleyicisi (salt ekleme, NFR-14);
  saklama işi `set_config('uniclubs.audit_retention','on', true)` ile silebilir

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# app/modules/audit/models.py ile aynı SQL (migrationlar uygulama koduna bağlanmaz)
APPEND_ONLY_FN = """
CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF current_setting('uniclubs.audit_retention', true) = 'on' THEN
      RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_logs salt eklemelidir: silme yasak';
  END IF;
  -- tek istisna: kullanıcı silinince FK (ON DELETE SET NULL) actor_id'yi boşaltır
  IF OLD.actor_id IS NOT NULL AND NEW.actor_id IS NULL
     AND to_jsonb(NEW) - 'actor_id' = to_jsonb(OLD) - 'actor_id' THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'audit_logs salt eklemelidir: güncelleme yasak';
END;
$$ LANGUAGE plpgsql
"""


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(
            sa.Column("token_version", sa.Integer(), nullable=False, server_default=sa.text("0"))
        )
    with op.batch_alter_table("login_attempts") as b:
        b.add_column(sa.Column("ip_address", sa.String(length=64), nullable=True))
        b.create_index("ix_login_email_ip", ["email", "ip_address"])
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    with op.batch_alter_table("password_reset_tokens") as b:
        b.create_index("ix_password_reset_tokens_user_id", ["user_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(APPEND_ONLY_FN)
        op.execute(
            "CREATE TRIGGER trg_audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs "
            "FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only()"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs")
        op.execute("DROP FUNCTION IF EXISTS audit_logs_append_only()")
    with op.batch_alter_table("password_reset_tokens") as b:
        b.drop_index("ix_password_reset_tokens_user_id")
    op.drop_table("password_reset_tokens")
    with op.batch_alter_table("login_attempts") as b:
        b.drop_index("ix_login_email_ip")
        b.drop_column("ip_address")
    with op.batch_alter_table("users") as b:
        b.drop_column("token_version")
