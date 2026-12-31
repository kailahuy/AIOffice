"""Add local mock billing, payment, secret and notification adapters."""
from alembic import op
import sqlalchemy as sa


revision = "20261230_04"
down_revision = "20261230_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "billing_ledger_entries" not in tables:
        op.create_table(
            "billing_ledger_entries",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(100), nullable=False),
            sa.Column("owner_id", sa.String(100), nullable=False),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("amount_minor", sa.BigInteger(), nullable=False),
            sa.Column("currency", sa.String(10), nullable=False, server_default="VND"),
            sa.Column("reference_id", sa.String(100), nullable=False),
            sa.Column("description", sa.String(500), nullable=False),
            sa.Column("mode", sa.String(20), nullable=False, server_default="LOCAL_MOCK"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_billing_ledger_entries_tenant_id", "billing_ledger_entries", ["tenant_id"])
        op.create_index("ix_billing_ledger_entries_owner_id", "billing_ledger_entries", ["owner_id"])
        op.create_index("ix_billing_ledger_entries_kind", "billing_ledger_entries", ["kind"])
        op.create_index("ix_billing_ledger_entries_reference_id", "billing_ledger_entries", ["reference_id"])
    if "mock_payments" not in tables:
        op.create_table(
            "mock_payments",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(100), nullable=False),
            sa.Column("owner_id", sa.String(100), nullable=False),
            sa.Column("idempotency_key", sa.String(100), nullable=False),
            sa.Column("amount_minor", sa.BigInteger(), nullable=False),
            sa.Column("currency", sa.String(10), nullable=False, server_default="VND"),
            sa.Column("status", sa.String(30), nullable=False, server_default="CREATED"),
            sa.Column("description", sa.String(500), nullable=False),
            sa.Column("mode", sa.String(20), nullable=False, server_default="MOCK_ONLY"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_mock_payments_tenant_id", "mock_payments", ["tenant_id"])
        op.create_index("ix_mock_payments_owner_id", "mock_payments", ["owner_id"])
        op.create_index("ix_mock_payments_idempotency_key", "mock_payments", ["idempotency_key"])
    if "local_secrets" not in tables:
        op.create_table(
            "local_secrets",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(100), nullable=False),
            sa.Column("owner_id", sa.String(100), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("encrypted_value", sa.Text(), nullable=False),
            sa.Column("mode", sa.String(20), nullable=False, server_default="LOCAL_ENCRYPTED"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_local_secrets_tenant_id", "local_secrets", ["tenant_id"])
        op.create_index("ix_local_secrets_owner_id", "local_secrets", ["owner_id"])
        op.create_index("ix_local_secrets_name", "local_secrets", ["name"])
    if "notification_outbox" not in tables:
        op.create_table(
            "notification_outbox",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(100), nullable=False),
            sa.Column("owner_id", sa.String(100), nullable=False),
            sa.Column("channel", sa.String(30), nullable=False, server_default="email"),
            sa.Column("recipient", sa.String(255), nullable=False),
            sa.Column("subject", sa.String(500), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="MOCK_SENT"),
            sa.Column("provider", sa.String(40), nullable=False, server_default="LOCAL_OUTBOX"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_notification_outbox_tenant_id", "notification_outbox", ["tenant_id"])
        op.create_index("ix_notification_outbox_owner_id", "notification_outbox", ["owner_id"])


def downgrade() -> None:
    for table in (
        "notification_outbox",
        "local_secrets",
        "mock_payments",
        "billing_ledger_entries",
    ):
        if table in set(sa.inspect(op.get_bind()).get_table_names()):
            op.drop_table(table)
