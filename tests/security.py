"""Executar uma vez no banco novo de tests/integration.sh antes da suíte comercial."""
import os
import re
import secrets
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import jwt
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth
from app.main import create_postgres_app
from app.schemas import UserCreate


@unittest.skipUnless(os.getenv("API_ENV") == "test" and
                     re.fullmatch(r"test_[0-9a-f]{16}", os.getenv("DB_NAME", "")),
                     "Use bash tests/integration.sh")
class SecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_postgres_app()
        cls.repo = cls.app.state.repository
        cls.addClassCleanup(cls.repo.engine.dispose)
        cls.client = TestClient(cls.app, base_url="http://testserver/api/v1/")
        cls.addClassCleanup(cls.client.close)
        cls.password = os.getenv("E2E_PASSWORD") or secrets.token_urlsafe(32)
        cls.first = UserCreate(username="admin_demo", role="admin", password=cls.password)
        auth.save(cls.repo, cls.first, bootstrap=True)
        cls.admin = cls.headers("admin_demo")
        for role in ("seller", "consultant"):
            response = cls.client.post("users", headers=cls.admin, json=dict(
                username=role+"_demo", password=cls.password, role=role))
            if response.status_code != 201:
                raise AssertionError("Falha no cadastro")
        cls.seller = cls.headers("seller_demo")
        cls.reader = cls.headers("consultant_demo")

    @classmethod
    def headers(cls, username):
        response = cls.client.post("auth/login", json=dict(username=username, password=cls.password))
        if response.status_code != 200:
            raise AssertionError("Falha no login")
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    def test_bootstrap_and_salts(self):
        with self.assertRaises(HTTPException) as exc:
            auth.save(self.repo, self.first, bootstrap=True)
        self.assertEqual(exc.exception.status_code, 409)
        with self.repo.transaction() as db:
            hashes = db.session.scalars(select(auth.C.password_hash)).all()
        self.assertTrue(all(h.startswith("$argon2id$") for h in hashes))
        self.assertEqual(len(hashes), len(set(hashes)))

    def test_login_and_privacy(self):
        with self.assertLogs(level="INFO") as logs:
            response = self.client.post("auth/login", json=dict(username="admin_demo",
                                                                password=self.password))
            result = response.json()
            self.assertEqual(set(result), {"access_token", "token_type", "expires_in"})
            self.assertEqual((result["token_type"], result["expires_in"]), ("Bearer", 900))
            listing = self.client.get("users?role=seller&active=true", headers=self.admin)
            self.assertEqual(listing.json()["total"], 1)
            self.assertEqual(set(listing.json()["items"][0]), {"id", "username", "active", "role"})
            failure = self.client.post("users", headers=self.admin, json=dict(
                username="seller_demo", password=self.password, role="seller"))
            self.assertEqual(failure.status_code, 409)
            bad = self.client.patch("users/1", headers=self.admin, json=dict(
                password=self.password, username="other"))
            self.assertEqual(bad.status_code, 422)
        output = str(logs.output) + listing.text + failure.text + bad.text
        for secret in (self.password, result["access_token"], self.admin["Authorization"][7:],
                       "$argon2", os.environ["JWT_SECRET"], os.environ["DB_PASSWORD"]):
            self.assertFalse(secret in output)

    def test_permissions_and_isolation(self):
        self.assertEqual(self.client.post("orders", headers=self.reader).status_code, 403)
        self.assertEqual(self.client.patch("products/1", headers=self.seller).status_code, 403)
        for method in ("GET", "PATCH"):
            self.assertEqual(self.client.request(method, "users/999", headers=self.seller).status_code, 403)
        def fetch(headers):
            return self.client.get("users/1", headers=headers).status_code
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(fetch, [self.admin, self.reader, {}, self.seller]*4)),
                             [200, 403, 401, 403]*4)

    def test_invalid_tokens(self):
        key = self.app.state.signing_key
        token = self.seller["Authorization"][7:]
        claims = jwt.decode(token, key, algorithms=["HS256"], audience=auth.AUDIENCE)
        self.assertEqual(claims["exp"] - claims["iat"], 900)
        now = int(time.time())
        expired = jwt.encode(claims | dict(iat=now-901, exp=now-1), key)
        for invalid in ("broken", token[:-8]+"modified", expired):
            response = self.client.get("products", headers={"Authorization": "Bearer "+invalid})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["www-authenticate"], "Bearer")
        forged_role = jwt.encode(claims | dict(role="admin"), key)
        self.assertEqual(self.client.get("users", headers={
            "Authorization": "Bearer "+forged_role}).status_code, 403)

    def test_revocation_and_roles(self):
        r = self.client.post("users", headers=self.admin, json=dict(
            username="temporary", password=self.password, role="consultant"))
        path = r.headers["location"].split("/api/v1/")[1]
        old = self.headers("temporary")
        def change(**fields):
            self.assertEqual(self.client.patch(path, headers=self.admin, json=fields).status_code, 200)
        change(role="admin")
        self.assertEqual(self.client.get("users", headers=old).status_code, 200)
        change(role="seller")
        self.assertEqual(self.client.get("users", headers=old).status_code, 403)
        change(password=self.password)
        self.assertEqual(self.client.get("orders", headers=old).status_code, 401)
        new = self.headers("temporary")
        change(active=False)
        self.assertEqual(self.client.get("orders", headers=new).status_code, 401)
        failures = []
        for name in ("temporary", "missing", "admin_demo"):
            password = secrets.token_urlsafe() if name == "admin_demo" else self.password
            result = self.client.post("auth/login", json=dict(username=name, password=password))
            self.assertEqual(result.status_code, 401)
            failures.append(result.text)
        self.assertEqual(len(set(failures)), 1)

    def test_last_admin(self):
        for change in (dict(active=False), dict(role="seller")):
            self.assertEqual(self.client.patch("users/1", headers=self.admin,
                                               json=change).status_code, 409)
        second = self.client.post("users", headers=self.admin, json=dict(
            username="backup", password=self.password, role="admin")).json()["id"]
        backup = self.headers("backup")
        gate = Barrier(2, timeout=10)
        def deactivate(pair):
            identifier, headers = pair
            gate.wait()
            return self.client.patch(f"users/{identifier}", headers=headers,
                                     json={"active": False}).status_code
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(deactivate, [(1, self.admin), (second, backup)]))
        self.assertEqual(sorted(codes), [200, 409])
        if codes[0] == 200:
            self.assertEqual(self.client.patch("users/1", headers=backup,
                                               json={"active": True}).status_code, 200)
            self.assertEqual(self.client.patch(f"users/{second}", headers=self.admin,
                                               json={"active": False}).status_code, 200)
