import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import Principal
from app.db import Base
from app.main import (
    create_mock_payment,
    get_local_billing,
    get_local_secret_value,
    list_mock_payments,
    list_notifications,
    put_local_secret,
    send_mock_email,
)
from app.schemas import LocalSecretRequest, MockEmailRequest, MockPaymentRequest


class LocalAdapterTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.admin = Principal("admin-1", "tenant-1", "admin")

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def test_mock_payment_is_idempotent_and_never_charges_real_money(self):
        payload = MockPaymentRequest(
            idempotency_key="checkout-demo-1",
            amount_minor=125000,
            description="VietShop demo order",
        )
        first = create_mock_payment(payload, self.db, self.admin)
        second = create_mock_payment(payload, self.db, self.admin)
        payments = list_mock_payments(self.db, self.admin)
        billing = get_local_billing(self.db, self.admin)

        self.assertFalse(first["idempotent"])
        self.assertTrue(second["idempotent"])
        self.assertFalse(first["real_charge"])
        self.assertEqual(len(payments), 1)
        self.assertEqual(billing["mode"], "LOCAL_MOCK")
        self.assertFalse(billing["real_charges"])
        self.assertEqual(billing["balance_minor"], 125000)

    def test_local_secret_is_encrypted_and_list_does_not_expose_value(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch(
                "app.core.local_adapters.settings.uploads_dir",
                str(Path(temp_dir) / "uploads"),
            ):
                created = put_local_secret(
                    "demo.openai",
                    LocalSecretRequest(
                        name="demo.openai",
                        value="sk-local-only",
                    ),
                    self.db,
                    self.admin,
                )
                stored = get_local_secret_value(
                    "demo.openai",
                    self.db,
                    self.admin,
                )
                from app.main import list_local_secrets
                listing = list_local_secrets(self.db, self.admin)

        self.assertEqual(created["mode"], "LOCAL_ENCRYPTED")
        self.assertEqual(stored["value"], "sk-local-only")
        self.assertNotIn("value", listing[0])
        self.assertTrue(listing[0]["has_value"])

    def test_mock_email_stays_in_local_outbox(self):
        response = send_mock_email(
            MockEmailRequest(
                recipient="buyer@example.test",
                subject="Đơn hàng demo",
                body="Đây chỉ là thông báo local.",
            ),
            self.db,
            self.admin,
        )
        rows = list_notifications(self.db, self.admin)

        self.assertFalse(response["real_message_sent"])
        self.assertEqual(response["provider"], "LOCAL_OUTBOX")
        self.assertEqual(rows[0]["status"], "MOCK_SENT")
        self.assertFalse(rows[0]["real_message_sent"])


if __name__ == "__main__":
    unittest.main()
