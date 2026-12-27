import unittest

from fastapi.testclient import TestClient

from app.main import create_app
from app.openapi import ErrorEnvelope
from app.schemas import CustomerCreate, CustomerPatch, OrderCreate, ProductCreate, ProductPatch, UserPatch


class OpenAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(create_app())
        cls.addClassCleanup(cls.client.close)
        cls.spec = cls.client.get("/openapi.json").json()
        cls.paths = cls.spec["paths"]
        cls.schemas = cls.spec["components"]["schemas"]

    def test_categories_and_permissions(self):
        tags = ["Autenticação", "Usuários", "Clientes", "Produtos", "Pedidos"]
        self.assertEqual([t["name"] for t in self.spec["tags"]], tags)
        self.assertEqual(sum(map(len, self.paths.values())), 18)
        for path, methods in self.paths.items():
            resource = path.split("/")[3]
            index = ["auth", "users", "customers", "products", "orders"].index(resource)
            for op in methods.values():
                self.assertEqual(op["tags"], [tags[index]])
                self.assertIn("admin" if index else "Público", op["description"])
                for param in op.get("parameters", []):
                    self.assertTrue(param["description"])

    def test_error_contract(self):
        for methods in self.paths.values():
            for op in methods.values():
                for code in ("401", "422", "500", "503"):
                    body = op["responses"][code]["content"]["application/json"]
                    self.assertEqual(body["schema"]["$ref"], "#/components/schemas/ErrorEnvelope")
                    ErrorEnvelope.model_validate(body["example"])
        actual = self.client.get("/api/v1/users")
        documented = self.paths["/api/v1/users"]["get"]["responses"]["401"]
        self.assertEqual(actual.json(), documented["content"]["application/json"]["example"])
        self.assertEqual(actual.headers["www-authenticate"], "Bearer")

    def test_examples_and_patch(self):
        for model in (CustomerCreate, CustomerPatch, OrderCreate, ProductCreate, ProductPatch, UserPatch):
            definition = self.schemas[model.__name__]
            model.model_validate(definition["examples"][0])
            if model.__name__.endswith("Patch"):
                self.assertEqual(definition["minProperties"], 1)
                for field in definition["properties"].values():
                    self.assertNotIn("anyOf", field)
        for name in ("Login", "UserCreate"):
            self.assertFalse(self.schemas[name]["examples"][0]["password"])

    def test_orders_and_swagger(self):
        op = self.paths["/api/v1/orders"]["post"]
        self.assertEqual(op["parameters"][0]["name"], "Idempotency-Key")
        self.assertTrue(op["parameters"][0]["required"])
        self.assertIn("Location", op["responses"]["201"]["headers"])
        self.assertTrue({"200", "201", "400", "403", "404", "409", "415"} <= op["responses"].keys())
        self.assertIn("SwaggerUIBundle", self.client.get("/docs").text)

    def test_unsupported_media_on_bodyless_routes(self):
        from app.auth import current_actor
        from app.schemas import Actor

        app = create_app()
        app.dependency_overrides[current_actor] = lambda request: Actor(id=1, role="admin")
        with TestClient(app) as client:
            for path, methods in self.paths.items():
                for method, op in methods.items():
                    if "requestBody" in op:
                        continue
                    with self.subTest(path=path, method=method):
                        response = client.request(method, path.replace("{id}", "1"),
                                                  content="demo", headers={"Content-Type": "text/plain"})
                        self.assertEqual(response.status_code, 415)
                        self.assertIn("415", op["responses"])
                        example = op["responses"]["415"]["content"]["application/json"]["example"]
                        self.assertEqual(response.json(), example)
