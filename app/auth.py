"""Autenticação por requisição e administração transacional no PostgreSQL."""
import os
import re
import secrets
import time
from functools import cache

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request
from sqlalchemy import func, insert, select, update

from app.models import User as Model
from app.schemas import Actor, Login, Token, User, UserCreate, UserPatch

USERS = Model.__table__
C = USERS.c
PUBLIC = (C.id, C.username, C.role, C.active)
ISSUER = "enterprise-rest-api"
AUDIENCE = "commerce-v1"
HASHER = PasswordHasher(type=Type.ID)


def signing_key():
    value = os.getenv("JWT_SECRET", "")
    if not re.fullmatch("[0-9a-f]{64}", value) or len(set(value)) < 8:
        raise ValueError("Configure JWT_SECRET com 32 bytes aleatórios em hexadecimal.")
    return bytes.fromhex(value)


@cache
def dummy_hash():
    return HASHER.hash(secrets.token_urlsafe(32))


def login(repo, key, data: Login):
    if not key or not re.fullmatch("[a-z0-9_]{3,40}", data.username) or len(data.password) > 128:
        raise HTTPException(401)
    with repo.transaction() as db:
        row = db.session.execute(select(C.id, C.password_hash, C.active, C.credential_version)
                                 .where(C.username == data.username)).one_or_none()
    fallback = dummy_hash()
    try:
        HASHER.verify(row.password_hash if row else fallback, data.password.get_secret_value())
    except (VerificationError, InvalidHashError):
        raise HTTPException(401) from None
    if not row or not row.active:
        raise HTTPException(401)
    now = int(time.time())
    claims = dict(iss=ISSUER, aud=AUDIENCE, sub=str(row.id), iat=now,
                  exp=now + 900, ver=row.credential_version)
    return Token(access_token=jwt.encode(claims, key, algorithm="HS256"))


def decode(token, key):
    try:
        claims = jwt.decode(token, key, algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
                            options={"strict_aud": True,
                                     "require": ["iss", "aud", "sub", "iat", "exp", "ver"]})
        if (any(type(claims[k]) is not int for k in ("iat", "exp", "ver"))
                or claims["exp"] - claims["iat"] != 900 or claims["ver"] < 1
                or not re.fullmatch("[1-9][0-9]{0,18}", claims["sub"])
                or int(claims["sub"]) >= 2**63):
            raise ValueError
        return int(claims["sub"]), claims["ver"]
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError, RecursionError):
        raise HTTPException(401) from None


def current_actor(request: Request):
    headers = request.headers.getlist("authorization")
    key = request.app.state.signing_key
    if not key or len(headers) != 1 or not re.fullmatch(
        r"(?i:Bearer) [A-Za-z0-9_.-]{1,4096}", headers[0]
    ):
        raise HTTPException(401)
    identifier, version = decode(headers[0][7:], key)
    with request.app.state.repository.transaction() as db:
        role = db.session.scalar(select(C.role).where(
            C.id == identifier, C.active, C.credential_version == version))
    if not role:
        raise HTTPException(401)
    return Actor(id=identifier, role=role)


def user(session, identifier):
    row = session.execute(select(*PUBLIC).where(C.id == identifier)).mappings().one_or_none()
    if not row:
        raise HTTPException(404)
    return User(**row)


def save(repo, data: UserCreate | UserPatch, *, identifier=None, bootstrap=False):
    values = data.model_dump(exclude={"password"}, exclude_none=True)
    if data.password is not None:
        values["password_hash"] = HASHER.hash(data.password.get_secret_value())
    with repo.transaction() as db:
        session = db.session
        # Mesma trava para provisionamento, criação e alterações até o commit.
        session.execute(select(func.pg_advisory_xact_lock(51005)))
        if bootstrap and session.scalar(select(C.id).limit(1)) is not None:
            raise HTTPException(409)
        if identifier is None:
            identifier = session.scalar(insert(USERS).values(**values).returning(C.id))
        else:
            if data.password is not None:
                values["credential_version"] = C.credential_version + 1
            session.execute(update(USERS).where(C.id == identifier).values(**values))
        result = user(session, identifier)
        if session.scalar(select(C.id).where(C.active, C.role == "admin").limit(1)) is None:
            raise HTTPException(409)
        return result
