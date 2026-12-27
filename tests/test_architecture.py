import json
import os
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import BigInteger, CheckConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

from app.main import create_app
from app.models import Base


tables = Base.metadata.tables


class ArchitectureTests(unittest.TestCase):
    def test_app_has_contract_routes(self):
        with patch.dict(os.environ, {}, clear=True):
            app = create_app()
        self.assertEqual(app.state.settings.environment, "local")
        self.assertFalse(app.debug)
        self.assertEqual(set(app.openapi()["paths"]), {
            "/api/v1/" + path for path in ("auth/login", "users", "users/{id}",
                "customers", "customers/{id}", "products",
                "products/{id}", "orders", "orders/{id}", "orders/{id}/items", "orders/{id}/cancel")
        })

    def test_settings_are_read_per_instance(self):
        with patch.dict(os.environ, API_ENV="test"):
            self.assertEqual(create_app().state.settings.environment, "test")
        with patch.dict(os.environ, API_ENV="invalid"):
            with self.assertRaisesRegex(ValueError, "API_ENV"):
                create_app()

    def test_postgresql_ddl_compiles_offline(self):
        configure_mappers()
        dialect = postgresql.dialect()
        self.assertEqual(set(tables), {"customers", "products", "users", "orders",
                                       "order_items", "order_requests"})
        for table in Base.metadata.sorted_tables:
            ddl = str(CreateTable(table).compile(dialect=dialect))
            self.assertIn("PRIMARY KEY", ddl)
            for index in table.indexes:
                self.assertIn("CREATE INDEX", str(CreateIndex(index).compile(dialect=dialect)))
            for fk in table.foreign_keys:
                self.assertIsInstance(fk.parent.type, BigInteger)
                self.assertIsNone(fk.ondelete)

    def test_identity_and_required_fields(self):
        for name in ("customers", "products", "orders", "users"):
            self.assertTrue(tables[name].c.id.identity.always)
            self.assertIsInstance(tables[name].c.id.type, BigInteger)
        nullable = {str(c) for t in tables.values() for c in t.c if c.nullable}
        self.assertEqual(nullable, {"orders.cancelled_by", "orders.cancelled_at",
                                    "order_requests.order_id"})

    def test_keys_and_ownership(self):
        for name, fields in [("order_items", ["order_id", "product_id"]),
                             ("order_requests", ["user_id", "idempotency_key"])]:
            self.assertEqual(tables[name].primary_key.columns.keys(), fields)
        for name, fields in [("customers", ["code"]), ("products", ["sku"]),
                             ("users", ["username"]), ("orders", ["id", "user_id"]),
                             ("order_requests", ["order_id"])]:
            self.assertIn(fields, [c.columns.keys() for c in tables[name].constraints
                                   if isinstance(c, UniqueConstraint)])
        links = {tuple((fk.parent.name, fk.target_fullname) for fk in c.elements)
                 for c in tables["order_requests"].foreign_key_constraints}
        self.assertIn((("order_id", "orders.id"), ("user_id", "orders.user_id")), links)
        self.assertEqual(tables["order_requests"].c.idempotency_key.type.collation, "C")

    def test_checks_and_credentials(self):
        users = tables["users"].c
        self.assertNotIn("password", users)
        self.assertEqual(users.credential_version.server_default.arg, "1")
        checks = {c.name: str(c.sqltext) for t in tables.values()
                  for c in t.constraints if isinstance(c, CheckConstraint)}
        self.assertIn("consultant", checks["ck_users_valid_role"])
        self.assertIn("cancelled_at >= created_at", checks["ck_orders_cancellation"])
        self.assertIn("BETWEEN 1 AND 9999", checks["ck_order_items_quantity_range"])
        self.assertIn("quantity * unit_price", checks["ck_order_items_subtotal_exact"])
        self.assertIn("{8,64}", checks["ck_order_requests_key_format"])

    def test_money_and_sample(self):
        for table, column, precision in [("products", "price", 12), ("orders", "total", 18),
                                         ("order_items", "unit_price", 12),
                                         ("order_items", "subtotal", 16)]:
            kind = tables[table].c[column].type
            self.assertEqual((kind.precision, kind.scale, kind.python_type),
                             (precision, 2, Decimal))
        sample = json.loads(Path("examples/commerce.json").read_text())
        prices = {row["id"]: Decimal(row["price"]) for row in sample["products"]}
        lines = sample["sale"]["body"]["items"]
        expected = sample["sale"]["expected"]
        amounts = [prices[row["product_id"]] * row["quantity"] for row in lines]
        self.assertEqual(amounts, [Decimal(i["subtotal"]) for i in expected["items"]])
        self.assertEqual(sum(amounts), Decimal("27.70"))
        change = sample["price_change"]
        prices[change["product_id"]] = Decimal(change["price"])
        self.assertEqual(sum(prices[i["product_id"]] * i["quantity"] for i in lines),
                         Decimal("31.20"))
