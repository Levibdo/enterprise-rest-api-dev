import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from app.auth import current_actor
from app.main import create_app
from app.schemas import Actor


class CommerceTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.dependency_overrides[current_actor] = lambda request: self.app.state.actor
        self.client = TestClient(self.app, base_url="http://testserver/api/v1/")
        self.addCleanup(self.client.close)
        self.sample = json.loads(Path("examples/commerce.json").read_text())
        self.body = self.sample["sale"]["body"]
        self.act(1, "admin")
        for resource in ("customers", "products"):
            for row in self.sample[resource]:
                body = {k: v for k, v in row.items() if k != "id"}
                response = self.client.post(resource, json=body)
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json(), row)
                self.assertEqual(response.headers["location"], f"/api/v1/{resource}/{row['id']}")

    def act(self, identifier, role):
        self.app.state.actor = Actor(id=identifier, role=role)

    def sale(self, body=None, key="demo-order-001"):
        return self.client.post("orders", json=self.body if body is None else body,
                                headers={"Idempotency-Key": key})

    def error(self, response, status):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(set(response.json()), {"error"})
        self.assertEqual(set(response.json()["error"]), {"fields", "message", "code"})

    def test_default_denies_spoofing_and_isolates_instances(self):
        app = create_app()
        with TestClient(app) as client:
            for method in ("GET", "POST"):
                r = client.request(method, "/api/v1/orders", headers={"X-Role": "admin",
                                   "Authorization": "Bearer fictitious"})
                self.error(r, 401)
                self.assertEqual(r.headers["www-authenticate"], "Bearer")
            app.dependency_overrides[current_actor] = lambda request: app.state.actor
            app.state.actor = Actor(id=1, role="admin")
            self.assertEqual(client.get("/api/v1/products").json()["total"], 0)

    def test_profiles(self):
        self.act(3, "consultant")
        self.assertEqual(self.client.get("customers").status_code, 200)
        self.error(self.sale(), 403)
        self.error(self.client.patch("products/99", json={"price": "2"}), 403)
        self.act(2, "seller")
        self.error(self.client.patch("products/1", json={"price": "2"}), 403)
        self.error(self.client.patch("customers/1", json={"active": True}), 403)
        self.error(self.client.post("customers", json=self.sample["customers"][1]), 422)
        self.error(self.client.post("customers", json=dict(code="CX", name="Lua", active=False)), 403)
        r = self.client.patch("customers/1", json={"name": "  Lua  Azul "})
        self.assertEqual(r.json()["name"], "Lua  Azul")

    def test_catalog_constraints(self):
        for name in (" ", "a\tb", "X"*121, None, 4):
            self.error(self.client.patch("customers/1", json={"name": name}), 422)
        for fields in ({}, {"price": None}, {"sku": "P"}, {"active": 0}):
            self.error(self.client.patch("products/1", json=fields), 422)
        for code in ("c001", "_A", "A"*33, 1):
            self.error(self.client.post("customers", json=dict(code=code, name="Lua")), 422)
        self.error(self.client.post("customers", json=dict(code=" C002 ", name="Lua")), 409)
        self.error(self.client.post("products", json=dict(sku="P004", name="Lua", price="1")), 409)
        r = self.client.post("customers", json=dict(code=" 0001 ", name="Lua"))
        self.assertEqual(r.json()["code"], "0001")
        self.assertEqual(self.client.get("customers?code=0001").json()["items"], [r.json()])

    def test_money(self):
        for price in (1, 1.5, True, "1.005", "1.000", "-1", "+1", "1e1", "1,00",
                      "NaN", "Infinity", " 1", "10000000000", "１"):
            self.error(self.client.patch("products/1", json={"price": price}), 422)
        for price, expected in [("2.4", "2.40"), ("0", "0.00"), ("9999999999.99", "9999999999.99")]:
            r = self.client.patch("products/1", json={"price": price})
            self.assertEqual(r.json()["price"], expected)
        body = dict(customer_id=1, items=[dict(product_id=1, quantity=9999)])
        self.assertEqual(self.sale(body).json()["total"], "99989999999900.01")

    def test_sale_history_and_replay(self):
        self.act(2, "seller")
        response = self.sale()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.headers["location"], "/api/v1/orders/1")
        order = response.json()
        self.assertEqual(order["user_id"], 2)
        self.assertEqual(order["total"], "27.70")
        self.assertEqual(sum(i["quantity"] for i in order["items"]), 6)
        self.assertEqual(order["items"], [dict(order_id=1, **i)
                         for i in self.sample["sale"]["expected"]["items"]])
        self.act(1, "admin")
        self.client.patch("products/1", json={"price": "12.00"})
        self.act(2, "seller")
        replay = self.sale(self.body | {"items": self.body["items"][::-1]})
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json(), order)
        new = self.sale(key="demo-order-002").json()
        self.assertEqual(new["total"], "31.20")
        self.assertEqual(Decimal(order["total"]) + Decimal(new["total"]), Decimal("58.90"))
        self.assertEqual(self.client.get("orders/1").json(), order)
        self.assertEqual(self.client.get("orders/1/items?page_size=1&page=2").json()["items"],
                         order["items"][1:2])

    def test_identity_and_conflicts(self):
        self.sale()
        changed = deepcopy(self.body)
        changed["items"][0]["quantity"] = 1
        self.error(self.sale(changed), 409)
        self.error(self.sale(self.body | {"customer_id": 2}), 409)
        self.client.patch("products/1", json={"active": False})
        self.assertEqual(self.sale().status_code, 200)
        self.error(self.sale(key="another-key"), 409)
        self.client.patch("products/1", json={"active": True})
        self.act(2, "seller")
        self.assertEqual(self.sale().json()["id"], 2)

    def test_limits_and_references(self):
        for quantity in (0, -1, 10000, True, "1", 1.0, None):
            body = dict(customer_id=1, items=[dict(product_id=1, quantity=quantity)])
            r = self.sale(body)
            self.error(r, 422)
            self.assertEqual(r.json()["error"]["fields"], ["items[0].quantity"])
        for lines in ([], self.body["items"]*2, [dict(product_id=i, quantity=1) for i in range(1,102)]):
            self.error(self.sale(self.body | {"items": lines}), 422)
        for field in ("user_id", "total", "status", "id"):
            self.error(self.sale(self.body | {field: 1}), 422)
        for identifier, code in [(99, 404), (2, 409)]:
            self.error(self.sale(self.body | {"customer_id": identifier}), code)
        for identifier, code in [(99, 404), (4, 409)]:
            body = deepcopy(self.body)
            body["items"][-1]["product_id"] = identifier
            self.error(self.sale(body), code)
        self.assertEqual(self.client.get("orders").json()["total"], 0)
        free = self.sale(dict(customer_id=1, items=[dict(product_id=3, quantity=9999)]))
        self.assertEqual(free.json()["total"], "0.00")
        self.assertEqual(free.json()["id"], 1)

    def test_key_validation(self):
        self.error(self.client.post("orders", json=self.body), 422)
        for key in ("short", "a"*65, "abcdefgh!"):
            self.error(self.sale(key=key), 422)
        self.assertEqual(self.sale(key="a"*8).status_code, 201)
        self.assertEqual(self.sale(key="A"*8).status_code, 201)

    def test_cancellation_and_filters(self):
        self.act(2, "seller")
        order = self.sale().json()
        day = order["created_at"][:10]
        url = f"orders?from={day}&to={day}&customer_id=1&status=confirmed"
        summary = self.client.get(url).json()["items"][0]
        self.assertNotIn("items", summary)
        self.act(4, "seller")
        self.error(self.client.post("orders/1/cancel"), 403)
        self.act(2, "seller")
        r = self.client.post("orders/1/cancel").json()
        self.assertEqual(r["status"], "cancelled")
        self.assertEqual(r["cancelled_by"], 2)
        self.assertIsNotNone(r["cancelled_at"])
        self.assertEqual(r["items"], order["items"])
        self.assertEqual(self.sale().json(), r)
        self.act(1, "admin")
        self.assertEqual(self.client.post("orders/1/cancel").json(), r)
        self.assertEqual(self.client.get(url).json()["total"], 0)

    def test_pagination(self):
        for page, ids in [(1, [1, 2]), (2, [3, 4]), (3, [])]:
            result = self.client.get(f"products?page_size=2&page={page}").json()
            self.assertEqual(result["total"], 4)
            self.assertEqual([i["id"] for i in result["items"]], ids)
        self.assertEqual(self.client.get("products?active=true").json()["total"], 3)
        self.assertEqual(self.client.get("products?active=false&sku=P004").json()["total"], 1)
        for query in ("active=1", "sku=invalid", "page=1.0", "page_size=101", "page=0",
                      "extra=1", "page=1&page=1"):
            self.error(self.client.get("products?" + query), 422)
        for query in ("from=2025-02-29", "from=2025-01-02&to=2025-01-01", "to=20250101"):
            self.error(self.client.get("orders?" + query), 422)

    def test_http_errors(self):
        self.error(self.client.post("products", content="{", headers={"Content-Type":"application/json"}), 400)
        self.error(self.client.post("products", content="{}"), 415)
        self.error(self.client.post("products", json={"name":"Lua", "price":"1"}), 422)
        self.error(self.client.get("orders/99"), 404)
        self.error(self.client.get("products/0"), 422)
        self.sale()
        self.error(self.client.delete("orders/1"), 405)
        r = self.client.patch("customers/1", json={"private-input": "not-for-response"})
        self.error(r, 422)
        self.assertNotIn("private-input", r.text)
        self.assertNotIn("not-for-response", r.text)

    def test_same_key_in_one_process(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.sale(), range(2)))
        self.assertEqual(sorted(r.status_code for r in results), [200, 201])
        self.assertEqual(results[0].json(), results[1].json())

    def test_hundred_items_and_ordering(self):
        for number in range(5, 102):
            r = self.client.post("products", json=dict(sku=f"S{number}", name="Demo", price="1"))
            self.assertEqual(r.status_code, 201)
        ids = [1, 2, 3, *range(5, 102)]
        response = self.sale(dict(customer_id=1, items=[
            dict(product_id=i, quantity=1) for i in reversed(ids)
        ]))
        self.assertEqual(response.status_code, 201)
        self.assertEqual([item["product_id"] for item in response.json()["items"]], ids)
        self.assertEqual(response.json()["total"], "109.65")

    def test_invalid_identifiers_and_extra_fields(self):
        for value in (True, 1.0, "1", 0, 2**63):
            self.error(self.sale(self.body | {"customer_id": value}), 422)
        for field in ("unit_price", "subtotal", "order_id"):
            body = deepcopy(self.body)
            body["items"][0][field] = 1
            self.error(self.sale(body), 422)
        self.error(self.client.post("orders/1/cancel", json={}), 422)
        self.error(self.client.post("orders", json=self.body, headers=[
            ("Idempotency-Key", "abcdefgh"), ("Idempotency-Key", "ijklmnop")
        ]), 422)

    def test_customer_deactivation(self):
        self.act(2, "seller")
        response = self.client.post("customers", json=dict(code="C003", name="Lua"))
        self.assertEqual(response.status_code, 201)
        self.act(1, "admin")
        self.client.patch("customers/3", json={"active": False})
        self.assertFalse(self.client.get("customers/3").json()["active"])
        self.error(self.sale(self.body | {"customer_id": 3}), 409)
        self.assertEqual(self.client.get("products/1").json()["price"], "10.25")
