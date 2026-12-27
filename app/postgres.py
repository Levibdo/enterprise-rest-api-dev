"""Unidade de trabalho PostgreSQL. Uma sessão curta por operação HTTP."""

import os
from contextlib import contextmanager
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import Date, URL, cast, create_engine, func, select, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app import models, schemas

CUSTOMERS = models.Customer.__table__
PRODUCTS = models.Product.__table__
ORDERS = models.Order.__table__
ITEMS = models.OrderItem.__table__
REQUESTS = models.OrderRequest.__table__
TABLES = {"customers": CUSTOMERS, "products": PRODUCTS, "orders": ORDERS}
TABLES["users"] = select(models.User.id, models.User.username, models.User.role, models.User.active).subquery()
OUTPUT = {"customers": schemas.Customer, "products": schemas.Product, "orders": schemas.Order}


def make_engine():
    password = os.environ.get("DB_PASSWORD")
    if not password:
        raise ValueError("Configure DB_PASSWORD.")
    url = URL.create("postgresql+psycopg", username=os.environ["DB_USER"], password=password,
                     host="db", database=os.environ["DB_NAME"])
    return create_engine(url, pool_pre_ping=True, hide_parameters=True, pool_timeout=10,
                         connect_args={"connect_timeout": 5,
                                       "options": "-c timezone=UTC -c lock_timeout=10000"})


def public(row):
    return {k: format(v, ".2f") if isinstance(v, Decimal) else v for k, v in row.items()}


class PostgresRepository:
    def __init__(self, engine):
        self.engine = engine

    @contextmanager
    def transaction(self):
        # Saída do contexto confirma antes de a rota entregar a resposta.
        try:
            with Session(self.engine) as session, session.begin():
                yield PostgresOperations(session)
        except IntegrityError as exc:
            if exc.orig.sqlstate == "23505":
                raise HTTPException(409) from None
            raise HTTPException(500) from None
        except SQLAlchemyError:
            # Uma perda de conexão no COMMIT não confirma rollback.
            raise HTTPException(503) from None


class PostgresOperations:
    def __init__(self, session):
        self.session = session

    def get(self, resource, identifier, *, lock=False):
        table = TABLES[resource]
        stmt = select(table).where(table.c.id == identifier)
        if lock:
            stmt = stmt.with_for_update()
        result = self.session.execute(stmt).mappings().one_or_none()
        if result is None:
            raise HTTPException(404)
        values = public(result)
        if table is ORDERS:
            stmt = select(ITEMS).where(ITEMS.c.order_id == identifier).order_by(ITEMS.c.product_id)
            values["items"] = tuple(public(i) for i in self.session.execute(stmt).mappings())
        return OUTPUT[resource](**values)

    def page(self, resource, page, size, *, start=None, to=None, **filters):
        table = TABLES[resource]
        conditions = [table.c[k] == v for k, v in filters.items() if v is not None]
        if start:
            conditions.append(cast(ORDERS.c.created_at, Date) >= start)
        if to:
            conditions.append(cast(ORDERS.c.created_at, Date) <= to)
        # Contagem e página no mesmo snapshot, inclusive em páginas vazias.
        count = select(func.count().label("records_total")).select_from(table).where(*conditions).subquery()
        rows = (select(table).where(*conditions).order_by(table.c.id)
                .offset(min((page - 1) * size, 2**63 - 1)).limit(size).subquery())
        stmt = (select(*count.c, *rows.c).select_from(count.outerjoin(rows, onclause=true()))
                .order_by(rows.c.id))
        results = self.session.execute(stmt).all()
        items = [public({k: row._mapping[k] for k in rows.c.keys()})
                 for row in results if row.id is not None]
        return dict(items=items, page=page, page_size=size, total=results[0].records_total)

    def register(self, resource, data):
        table = TABLES[resource]
        fields = data.model_dump()
        if table is PRODUCTS:
            fields["price"] = Decimal(fields["price"])
        identifier = self.session.scalar(insert(table).values(**fields).returning(table.c.id))
        return self.get(resource, identifier)

    def update(self, resource, identifier, changes):
        table = TABLES[resource]
        if "price" in changes:
            changes["price"] = Decimal(changes["price"])
        self.session.execute(update(table).where(table.c.id == identifier).values(**changes))
        return self.get(resource, identifier)

    def reserve(self, user_id, key, body):
        scope = dict(user_id=user_id, idempotency_key=key)
        stmt = (insert(REQUESTS).values(**scope, canonical_body=body)
                .on_conflict_do_nothing(constraint=REQUESTS.primary_key)
                .returning(REQUESTS.c.user_id))
        if self.session.scalar(stmt) is not None:
            return None
        # READ COMMITTED vê o vencedor após a espera no índice único.
        row = self.session.execute(select(REQUESTS).filter_by(**scope)).one()
        if row.canonical_body != body:
            raise HTTPException(409)
        if row.order_id is None:
            raise HTTPException(503)
        return row.order_id

    def save(self, key, body, header, lines):
        values = dict(header, total=Decimal(header["total"]))
        identifier = self.session.scalar(insert(ORDERS).values(**values).returning(ORDERS.c.id))
        for line in lines:
            fields = dict(line, order_id=identifier, unit_price=Decimal(line["unit_price"]),
                          subtotal=Decimal(line["subtotal"]))
            self.session.execute(insert(ITEMS).values(**fields))
        link = (update(REQUESTS).where(REQUESTS.c.user_id == header["user_id"],
                                       REQUESTS.c.idempotency_key == key,
                                       REQUESTS.c.order_id.is_(None))
                .values(order_id=identifier).returning(REQUESTS.c.order_id))
        if self.session.scalar(link) != identifier:
            raise HTTPException(500)
        return self.get("orders", identifier)
