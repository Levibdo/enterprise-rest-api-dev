import os
import secrets
import time
import unittest
from unittest.mock import patch

import jwt
from fastapi import HTTPException
from pydantic import ValidationError

from app import auth
from app.main import create_app
from app.schemas import UserCreate


class AuthTests(unittest.TestCase):
    def test_swagger(self):
        schema = create_app().openapi()
        self.assertEqual(schema["components"]["securitySchemes"]["HTTPBearer"]["scheme"], "bearer")
        for path, methods in schema["paths"].items():
            for operation in methods.values():
                self.assertEqual(bool(operation.get("security")), not path.endswith("/login"))

    def test_external_key_required(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                auth.signing_key()
            os.environ["JWT_SECRET"] = secrets.token_hex(32)
            self.assertEqual(len(auth.signing_key()), 32)

    def test_password_bounds(self):
        for size in (11, 12, 128, 129):
            value = secrets.token_hex(65)[:size]
            data = dict(username="test", role="seller", password=value)
            if size in (11, 129):
                with self.assertRaises(ValidationError):
                    UserCreate(**data)
            else:
                self.assertTrue(UserCreate(**data).password.get_secret_value() == value)

    def test_claims_and_signature(self):
        key = secrets.token_bytes(64)
        now = int(time.time())
        claims = dict(iss=auth.ISSUER, aud=auth.AUDIENCE, sub="1", ver=1, iat=now, exp=now+900)
        signed = jwt.encode(claims, key)
        self.assertEqual(auth.decode(signed, key), (1, 1))
        invalid = [jwt.encode(claims, key, algorithm="HS512"), jwt.encode(claims, secrets.token_bytes(32)),
                   signed[:-5] + "wrong", "malformed"]
        for change in [dict(iss="x"), dict(aud="x"), dict(sub="0"), dict(ver=True),
                       dict(iat=now+60, exp=now+960), dict(exp=now+901),
                       dict(iat=now-901, exp=now-1)]:
            invalid.append(jwt.encode(claims | change, key))
        for name in claims:
            invalid.append(jwt.encode({k: v for k, v in claims.items() if k != name}, key))
        for token in invalid:
            with self.assertRaises(HTTPException) as exc:
                auth.decode(token, key)
            self.assertEqual(exc.exception.status_code, 401)
