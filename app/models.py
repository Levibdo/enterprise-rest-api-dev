"""Mapeamentos PostgreSQL. Importar este módulo não cria conexões."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
    Identity, Integer, MetaData, Numeric, String, Text, UniqueConstraint, func, true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    })


class Entity:
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)


class Active:
    active: Mapped[bool] = mapped_column(server_default=true())


def name_check():
    return CheckConstraint(
        "name = btrim(name) AND name ~ '[^[:space:]]' AND name !~ '[[:cntrl:]]'",
        name="valid_name",
    )


class Customer(Entity, Active, Base):
    __tablename__ = "customers"
    code: Mapped[str] = mapped_column(String(32, collation="C"), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    __table_args__ = (
        CheckConstraint("id > 0", name="positive_id"),
        CheckConstraint("code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'", name="code_format"),
        name_check(),
    )


class Product(Entity, Active, Base):
    __tablename__ = "products"
    sku: Mapped[str] = mapped_column(String(32, collation="C"), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    __table_args__ = (
        CheckConstraint("id > 0", name="positive_id"),
        CheckConstraint("sku ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'", name="sku_format"),
        CheckConstraint("price BETWEEN 0 AND 9999999999.99", name="price_range"),
        name_check(),
    )


class User(Entity, Active, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(40, collation="C"), unique=True)
    role: Mapped[str] = mapped_column(String(10))
    password_hash: Mapped[str] = mapped_column(Text, deferred=True)
    credential_version: Mapped[int] = mapped_column(Integer, server_default="1")
    __table_args__ = (
        CheckConstraint("id > 0", name="positive_id"),
        CheckConstraint("username ~ '^[a-z0-9_]{3,40}$'", name="username_format"),
        CheckConstraint("role IN ('admin','seller','consultant')", name="valid_role"),
        CheckConstraint("btrim(password_hash) <> ''", name="hash_present"),
        CheckConstraint("credential_version > 0", name="positive_version"),
    )


class Order(Entity, Base):
    __tablename__ = "orders"
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True,
    )
    status: Mapped[str] = mapped_column(String(9), server_default="confirmed")
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    __table_args__ = (
        CheckConstraint("id > 0", name="positive_id"),
        UniqueConstraint("id", "user_id"),
        CheckConstraint("total BETWEEN 0 AND 9999999999999999.99", name="total_range"),
        CheckConstraint(
            "(status = 'confirmed' AND cancelled_at IS NULL AND cancelled_by IS NULL) OR "
            "(status = 'cancelled' AND cancelled_at IS NOT NULL AND cancelled_by IS NOT NULL "
            "AND cancelled_at >= created_at)", name="cancellation",
        ),
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id"), primary_key=True, index=True,
    )
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    __table_args__ = (
        CheckConstraint("quantity BETWEEN 1 AND 9999", name="quantity_range"),
        CheckConstraint("unit_price BETWEEN 0 AND 9999999999.99", name="price_range"),
        CheckConstraint("subtotal = quantity * unit_price", name="subtotal_exact"),
    )


class OrderRequest(Base):
    """Reserva por autor e chave. A associação ao pedido ocorre antes do commit."""

    __tablename__ = "order_requests"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64, collation="C"), primary_key=True)
    canonical_body: Mapped[dict] = mapped_column(JSONB)
    order_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    __table_args__ = (
        ForeignKeyConstraint(["order_id", "user_id"], ["orders.id", "orders.user_id"]),
        CheckConstraint("idempotency_key ~ '^[A-Za-z0-9_-]{8,64}$'", name="key_format"),
        CheckConstraint("jsonb_typeof(canonical_body) = 'object'", name="body_object"),
    )
