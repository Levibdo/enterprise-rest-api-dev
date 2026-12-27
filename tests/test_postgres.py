"""Exclusivo do projeto criado por tests/integration.sh."""

import json
import os
import re
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from app import services
from app.auth import current_actor
from app.main import create_postgres_app
from app.schemas import Actor, OrderCreate


@unittest.skipUnless(os.getenv("API_ENV") == "test" and
                     re.fullmatch(r"test_[0-9a-f]{16}", os.getenv("DB_NAME", "")),
                     "Use bash tests/integration.sh")
class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_postgres_app()
        cls.app.dependency_overrides[current_actor] = lambda request: cls.app.state.actor
        cls.repo = cls.app.state.repository
        cls.engine = cls.repo.engine
        cls.addClassCleanup(cls.engine.dispose)
        cls.client = TestClient(cls.app)
        cls.addClassCleanup(cls.client.close)
        cls.sample = json.loads(Path("examples/commerce.json").read_text())
        cls.body = cls.sample["sale"]["body"]
        cls.app.state.actor = Actor(id=1, role="admin")
        for resource in ("customers", "products"):
            for record in cls.sample[resource]:
                data = {k: v for k, v in record.items() if k != "id"}
                response = cls.client.post("/api/v1/" + resource, json=data)
                if response.status_code != 201 or response.json() != record:
                    raise AssertionError("Falha na preparação do catálogo de teste")

    def setUp(self):
        self.app.state.actor = Actor(id=2, role="seller")

    def sale(self, key, body=None):
        return self.client.post("/api/v1/orders", json=body or self.body,
                                headers={"Idempotency-Key": key})

    def scalar(self, sql, **params):
        with self.engine.connect() as connection:
            return connection.scalar(text(sql), params)

    def test_sample(self):
        original = self.sale("sample-01")
        self.assertEqual(original.status_code, 201)
        first = original.json()
        self.assertEqual(first["total"], "27.70")
        self.assertTrue(first["created_at"].endswith("Z"))
        self.assertEqual(sum(i["quantity"] for i in first["items"]), 6)
        self.app.state.actor = Actor(id=1, role="admin")
        self.assertEqual(self.client.patch("/api/v1/products/1",
                                           json={"price": "12.00"}).status_code, 200)
        self.app.state.actor = Actor(id=2, role="seller")
        replay = self.sale("sample-01", self.body | {"items": self.body["items"][::-1]})
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json(), first)
        self.assertEqual(self.sale("sample-02").json()["total"], "31.20")
        self.assertEqual(self.scalar("""
            SELECT sum(total) FROM orders JOIN order_requests ON orders.id=order_id
            WHERE idempotency_key IN ('sample-01','sample-02')
        """), Decimal("58.90"))
        url = f"/api/v1/orders/{first['id']}"
        cancelled = self.client.post(url + "/cancel").json()
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.client.post(url + "/cancel").json(), cancelled)
        self.assertEqual(self.sale("sample-01").json(), cancelled)
        self.assertEqual(self.sale("sample-01", self.body | {"customer_id": 2}).status_code, 409)
        self.assertEqual(self.client.get(url + "/items").json()["total"], 3)
        day = first["created_at"][:10]
        rows = self.client.get(f"/api/v1/orders?from={day}&to={day}&status=cancelled").json()
        self.assertEqual(rows["items"][0]["id"], first["id"])
        self.assertNotIn("items", rows["items"][0])
        self.app.state.actor = Actor(id=1, role="admin")
        self.assertEqual(self.sale("sample-01").status_code, 201)

    def test_database_constraints(self):
        self.assertEqual(self.scalar("SHOW server_version_num")[:2], "16")
        self.assertEqual(self.scalar("SHOW timezone"), "UTC")
        self.assertFalse(self.scalar("SELECT has_table_privilege('orders','DELETE')"))
        for statement, code in [
            ("UPDATE products SET price='NaN' WHERE id=1", "23514"),
            ("UPDATE products SET sku='P002' WHERE id=1", "23505"),
            ("INSERT INTO orders(customer_id,user_id,total) VALUES (999,1,0)", "23503"),
        ]:
            with self.assertRaises(DBAPIError) as error, self.engine.begin() as connection:
                connection.execute(text(statement))
            self.assertEqual(error.exception.orig.sqlstate, code)
        page = self.client.get("/api/v1/products?active=true&page=3&page_size=2").json()
        self.assertEqual((page["total"], page["items"]), (3, []))

    def test_concurrent_connections(self):
        gate = Barrier(2, timeout=10)
        actor = self.app.state.actor

        def submit():
            with self.repo.transaction() as db:
                pid = db.session.scalar(text("SELECT pg_backend_pid()"))
                gate.wait()
                order, created = services.place(db, actor, "parallel-01",
                                                OrderCreate(**self.body))
                return pid, order.id, created

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = list(pool.map(lambda _: submit(), range(2)))
        self.assertNotEqual(a[0], b[0])
        self.assertEqual(a[1], b[1])
        self.assertNotEqual(a[2], b[2])
        self.assertEqual(self.scalar("SELECT count(*) FROM order_items WHERE order_id=:id", id=a[1]), 3)

    def test_rollback_after_first_insert(self):
        def counts():
            return [self.scalar(f"SELECT count(*) FROM {table}")
                    for table in ("orders", "order_items", "order_requests")]

        before = counts()
        inserted = []

        def fail(connection, cursor, statement, parameters, context, many):
            if statement.startswith("INSERT INTO order_items"):
                inserted.append(cursor.rowcount)
                connection.exec_driver_sql("SELECT 1/0")

        event.listen(self.engine, "after_cursor_execute", fail)
        try:
            response = self.sale("rollback-01")
        finally:
            event.remove(self.engine, "after_cursor_execute", fail)
        self.assertEqual(inserted, [1])
        self.assertEqual(response.status_code, 503)
        self.assertEqual(counts(), before)
        self.assertEqual(self.sale("rollback-01").status_code, 201)

    def test_simulated_lost_ack(self):
        def lost_ack(session):
            raise OperationalError(None, None, RuntimeError("simulated"))

        event.listen(Session, "after_commit", lost_ack)
        try:
            response = self.sale("uncertain-01")
        finally:
            event.remove(Session, "after_commit", lost_ack)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("simulated", response.text)
        self.assertEqual(self.sale("uncertain-01").status_code, 200)
