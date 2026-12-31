"""Add tenant and audit indexes."""
from alembic import op
import sqlalchemy as sa


revision = "20261230_03"
down_revision = "20261230_02"
branch_labels = None
depends_on = None


INDEXES = [
    ("projects", "ix_projects_tenant_id", ["tenant_id"]),
    ("projects", "ix_projects_owner_id", ["owner_id"]),
    ("workflow_jobs", "ix_workflow_jobs_tenant_id", ["tenant_id"]),
    ("workflow_jobs", "ix_workflow_jobs_owner_id", ["owner_id"]),
    ("project_inputs", "ix_project_inputs_tenant_id", ["tenant_id"]),
    ("project_inputs", "ix_project_inputs_owner_id", ["owner_id"]),
    ("usage_records", "ix_usage_records_tenant_id", ["tenant_id"]),
    ("usage_records", "ix_usage_records_owner_id", ["owner_id"]),
    ("usage_records", "ix_usage_records_event_type", ["event_type"]),
    ("audit_logs", "ix_audit_logs_tenant_id", ["tenant_id"]),
    ("audit_logs", "ix_audit_logs_actor_id", ["actor_id"]),
    ("audit_logs", "ix_audit_logs_action", ["action"]),
]


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    for table, name, columns in INDEXES:
        if table not in tables:
            continue
        existing = {item["name"] for item in sa.inspect(bind).get_indexes(table)}
        if name not in existing:
            op.create_index(name, table, columns)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    for table, name, _columns in reversed(INDEXES):
        if table not in tables:
            continue
        existing = {item["name"] for item in sa.inspect(bind).get_indexes(table)}
        if name in existing:
            op.drop_index(name, table_name=table)
