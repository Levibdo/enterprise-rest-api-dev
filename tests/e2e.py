"""Fluxo exclusivo do Compose de teste. Só usa HTTP real, sem injeção de ator."""
import json
import os
import re
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from http.client import HTTPConnection
from threading import Barrier


class CommerceHTTP(unittest.TestCase):
    def call(self, method, path, status, role=None, data=None, key=None, media="application/json"):
        headers = {}
        if role:
            headers["Authorization"] = "Bearer " + self.tokens[role]
        if key:
            headers["Idempotency-Key"] = key
        if data is not None:
            headers["Content-Type"] = media
        client = HTTPConnection("127.0.0.1", 8001, timeout=20)
        try:
            client.request(method, "/api/v1/" + path,
                           None if data is None else json.dumps(data), headers)
            response = client.getresponse()
            self.assertIn(response.status, (status,) if isinstance(status, int) else status)
            body = json.loads(response.read())
            if response.status >= 400:
                self.assertEqual(set(body), {"error"})
                self.assertEqual(set(body["error"]), {"code", "message", "fields"})
            if response.status == 401:
                self.assertEqual(response.getheader("WWW-Authenticate"), "Bearer")
            if response.status == 201:
                self.assertEqual(response.getheader("Location"), f"/api/v1/{path}/{body['id']}")
            if isinstance(status, tuple):
                return response.status, body
            return body
        finally:
            client.close()

    def setUp(self):
        self.tokens = {}
        for role in ("admin", "seller", "consultant"):
            credentials = dict(username=role + "_demo", password=os.environ["E2E_PASSWORD"])
            self.tokens[role] = self.call("POST", "auth/login", 200, data=credentials)["access_token"]

    def get(self, path):
        return self.call("GET", path, 200, "consultant")

    def fixtures(self):
        customer = self.get("customers?code=E07&active=true")["items"][0]["id"]
        products = [self.get(f"products?sku=E07-{i}")["items"][0]["id"] for i in range(3)]
        return dict(customer_id=customer, items=[
            dict(product_id=product, quantity=q) for product, q in zip(products, (2, 3, 1))
        ])

    def test_flow(self):
        self.call("GET", "orders", 401)
        self.call("GET", "users", 403, "seller")
        self.call("POST", "orders", 403, "consultant")
        self.call("GET", "products", 415, "seller", {}, media="text/plain")
        self.call("POST", "customers", 201, "seller", dict(code="E07", name="Loja fictícia"))
        for i, price in enumerate(("10.25", "2.40", "0.00")):
            self.call("POST", "products", 201, "admin",
                      dict(sku=f"E07-{i}", name=f"Produto fictício {i}", price=price))
        data = self.fixtures()
        path = "products/" + str(data["items"][0]["product_id"])
        self.call("PATCH", path, 403, "seller", {"price": "12.00"})
        gate = Barrier(2, timeout=10)

        def submit(_):
            gate.wait()
            return self.call("POST", "orders", (200, 201), "seller", data, "e07-first")

        with ThreadPoolExecutor(2) as pool:
            a, b = sorted(pool.map(submit, range(2)), key=lambda result: result[0])
        self.assertEqual((a[0], b[0]), (200, 201))
        self.assertEqual(a[1], b[1])
        original = a[1]
        self.assertEqual(original["total"], "27.70")
        changed = dict(data, items=[dict(data["items"][0], quantity=1)])
        self.call("POST", "orders", 409, "seller", changed, "e07-first")
        self.call("PATCH", path, 200, "admin", {"price": "12.00"})
        data["items"].reverse()
        self.assertEqual(self.call("POST", "orders", 200, "seller", data, "e07-first"), original)
        # A referência inexistente falha após a reserva. Reusar a chave com outro corpo
        # deve funcionar, pois a tentativa anterior foi revertida.
        invalid = dict(data, customer_id=2**63 - 1)
        self.call("POST", "orders", 404, "seller", invalid, "e07-next")
        second = self.call("POST", "orders", 201, "seller", data, "e07-next")
        self.assertEqual(second["total"], "31.20")
        cancel = f"orders/{original['id']}/cancel"
        self.call("POST", cancel, 403, "consultant")
        cancelled = self.call("POST", cancel, 200, "seller")
        self.assertEqual(self.call("POST", cancel, 200, "seller"), cancelled)
        self.assertEqual(cancelled["cancelled_by"], original["user_id"])
        self.verify_history()

    def verify_history(self):
        data = self.fixtures()
        query = f"orders?customer_id={data['customer_id']}"
        pages = [self.get(query + f"&page_size=1&page={i}") for i in (1, 2, 3)]
        self.assertEqual([p["total"] for p in pages], [2, 2, 2])
        self.assertEqual(pages[2]["items"], [])
        first, second = [p["items"][0] for p in pages[:2]]
        self.assertLess(first["id"], second["id"])
        self.assertEqual(self.get(query + "&status=confirmed")["items"], [second])
        self.assertEqual(self.get(query + "&status=cancelled")["items"], [first])
        self.assertEqual(Decimal(first["total"]) + Decimal(second["total"]), Decimal("58.90"))
        replay = self.call("POST", "orders", 200, "seller", data, "e07-first")
        self.assertEqual((replay["id"], replay["status"]), (first["id"], "cancelled"))
        items = self.get(f"orders/{first['id']}/items")["items"]
        self.assertEqual([i["unit_price"] for i in items], ["10.25", "2.40", "0.00"])
        self.assertEqual(sum(i["quantity"] for i in items), 6)

    def test_after_recreation(self):
        self.verify_history()


if __name__ == "__main__":
    if not re.fullmatch(r"test_[0-9a-f]{16}", os.getenv("DB_NAME", "")):
        raise SystemExit("Use tests/integration.sh em projeto de teste.")
    unittest.main(argv=[sys.argv[0], "CommerceHTTP." + sys.argv[1]], verbosity=2)
