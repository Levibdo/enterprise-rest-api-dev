"""Acesso por coluna para autenticação e manutenção de usuários."""
from alembic import op

revision = "0002"
down_revision = "0001"

PRIVILEGES = """
    SELECT (username, password_hash, credential_version),
    INSERT (username, password_hash, role, active),
    UPDATE (password_hash, credential_version, role, active)
    ON users
"""


def upgrade():
    op.execute("GRANT " + PRIVILEGES + " TO commerce_app")


def downgrade():
    op.execute("REVOKE " + PRIVILEGES + " FROM commerce_app")
