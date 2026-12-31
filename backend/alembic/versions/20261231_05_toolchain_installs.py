"""Add consented toolchain installation audit records."""
from alembic import op
import sqlalchemy as sa


revision = "20261231_05"
down_revision = "20261230_04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "toolchain_installs" in set(sa.inspect(bind).get_table_names()):
        return
    op.create_table(
        "toolchain_installs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(100), nullable=False),
        sa.Column("owner_id", sa.String(100), nullable=False),
        sa.Column("consent_token", sa.String(100), nullable=False, unique=True),
        sa.Column("request_summary", sa.Text(), nullable=False),
        sa.Column("missing_tools", sa.JSON(), nullable=False),
        sa.Column("install_plan", sa.JSON(), nullable=False),
        sa.Column("mode", sa.String(30), nullable=False, server_default="ask"),
        sa.Column("status", sa.String(30), nullable=False, server_default="CONSENT_REQUIRED"),
        sa.Column("remember_consent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_toolchain_installs_tenant_id", "toolchain_installs", ["tenant_id"])
    op.create_index("ix_toolchain_installs_owner_id", "toolchain_installs", ["owner_id"])
    op.create_index("ix_toolchain_installs_consent_token", "toolchain_installs", ["consent_token"], unique=True)


def downgrade() -> None:
    op.drop_table("toolchain_installs")
