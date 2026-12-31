"""Add tenant ownership, usage and audit records."""
from alembic import op
import sqlalchemy as sa


revision = "20261230_02"
down_revision = "20261229_01"
branch_labels = None
depends_on = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    bind = op.get_bind()
    columns = {
        item["name"] for item in sa.inspect(bind).get_columns(table)
    }
    if column.name not in columns:
        op.add_column(table, column)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    ownership = [
        ("projects", sa.Column("tenant_id", sa.String(100), nullable=False, server_default="local")),
        ("projects", sa.Column("owner_id", sa.String(100), nullable=False, server_default="local-user")),
        ("workflow_jobs", sa.Column("tenant_id", sa.String(100), nullable=False, server_default="local")),
        ("workflow_jobs", sa.Column("owner_id", sa.String(100), nullable=False, server_default="local-user")),
        ("project_inputs", sa.Column("tenant_id", sa.String(100), nullable=False, server_default="local")),
        ("project_inputs", sa.Column("owner_id", sa.String(100), nullable=False, server_default="local-user")),
    ]
    for table, column in ownership:
        if table in tables:
            _add_column_if_missing(table, column)
    if "usage_records" not in tables:
        op.create_table(
            "usage_records",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.String(100), nullable=False),
            sa.Column("owner_id", sa.String(100), nullable=False),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=True),
            sa.Column("workflow_job_id", sa.String(36), sa.ForeignKey("workflow_jobs.id"), nullable=True),
            sa.Column("event_type", sa.String(80), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("detail", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    if "audit_logs" not in tables:
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.String(100), nullable=False),
            sa.Column("actor_id", sa.String(100), nullable=False),
            sa.Column("role", sa.String(30), nullable=False),
            sa.Column("action", sa.String(120), nullable=False),
            sa.Column("resource_type", sa.String(80), nullable=False),
            sa.Column("resource_id", sa.String(100), nullable=True),
            sa.Column("detail", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "audit_logs" in inspector.get_table_names():
        op.drop_table("audit_logs")
    if "usage_records" in inspector.get_table_names():
        op.drop_table("usage_records")
