"""Contrato por operação e implementação isolada para testes sem banco."""

from contextlib import contextmanager
from threading import RLock
from typing import ContextManager, Protocol

from fastapi import HTTPException

from app.schemas import Customer, Order, Product


class Operations(Protocol):
    def get(self, resource, identifier, *, lock=False): ...
    def page(self, resource, page, size, **filters): ...
    def register(self, resource, data): ...
    def update(self, resource, identifier, changes): ...
    def reserve(self, user_id, key, body) -> int | None: ...
    def save(self, key, body, header, lines) -> Order: ...


class Repository(Protocol):
    def transaction(self) -> ContextManager[Operations]: ...


class MemoryRepository:
    def __init__(self):
        self.rows = {"customers": {}, "products": {}, "orders": {}}
        self.requests = {}
        self._lock = RLock()

    @contextmanager
    def transaction(self):
        with self._lock:
            yield self

    def get(self, resource, identifier, *, lock=False):
        row = self.rows[resource].get(identifier)
        if row is None:
            raise HTTPException(404)
        return row

    def page(self, resource, page, size, *, start=None, to=None, **filters):
        selected = []
        for row in self.rows[resource].values():
            if any(v is not None and getattr(row, k) != v for k, v in filters.items()):
                continue
            if start and row.created_at.date() < start or to and row.created_at.date() > to:
                continue
            selected.append(row.model_dump(exclude={"items"}))
        offset = (page - 1) * size
        return dict(items=selected[offset:offset + size], total=len(selected), page=page, page_size=size)

    def register(self, resource, data):
        rows = self.rows[resource]
        model, field = (Customer, "code") if resource == "customers" else (Product, "sku")
        if any(getattr(row, field) == getattr(data, field) for row in rows.values()):
            raise HTTPException(409)
        row = model(id=len(rows) + 1, **data.model_dump())
        rows[row.id] = row
        return row

    def update(self, resource, identifier, changes):
        row = self.get(resource, identifier).model_copy(update=changes)
        self.rows[resource][identifier] = row
        return row

    def reserve(self, user_id, key, body):
        stored = self.requests.get((user_id, key))
        if stored:
            if stored[0] != body:
                raise HTTPException(409)
            return stored[1]
        return None

    def save(self, key, body, header, lines):
        identifier = len(self.rows["orders"]) + 1
        items = tuple(dict(order_id=identifier, **line) for line in lines)
        order = Order(id=identifier, items=items, **header)
        self.rows["orders"][identifier] = order
        self.requests[order.user_id, key] = body, identifier
        return order
