"""Add project input artifacts and queued input references."""
from alembic import op
import sqlalchemy as sa


revision = "20261229_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "workflow_jobs" in tables:
        columns = {
            column["name"]
            for column in sa.inspect(bind).get_columns("workflow_jobs")
        }
        if "input_ids" not in columns:
            op.add_column(
                "workflow_jobs",
                sa.Column(
                    "input_ids",
                    sa.JSON(),
                    nullable=False,
                    server_default=sa.text("'[]'"),
                ),
            )
    if "project_inputs" not in tables:
        op.create_table(
            "project_inputs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=True),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("media_type", sa.String(length=120), nullable=False),
            sa.Column("path", sa.Text(), nullable=False),
            sa.Column("size_bytes", sa.BigInteger(), nullable=False),
            sa.Column("sha256", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "project_inputs" in inspector.get_table_names():
        op.drop_table("project_inputs")
    columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("workflow_jobs")
    }
    if "input_ids" in columns:
        op.drop_column("workflow_jobs", "input_ids")
