from datetime import UTC, datetime
from decimal import Decimal, localcontext

from fastapi import HTTPException

from app.repository import Operations
from app.schemas import Actor, Order, OrderCreate


def place(db: Operations, actor: Actor, key: str, data: OrderCreate) -> tuple[Order, bool]:
    lines = sorted(data.items, key=lambda line: line.product_id)
    body = dict(customer_id=data.customer_id, items=[line.model_dump() for line in lines])
    existing = db.reserve(actor.id, key, body)
    if existing is not None:
        return db.get("orders", existing), False

    if not db.get("customers", data.customer_id, lock=True).active:
        raise HTTPException(409)
    items = []
    with localcontext() as context:
        context.prec = 28
        total = Decimal("0.00")
        for line in lines:
            product = db.get("products", line.product_id, lock=True)
            if not product.active:
                raise HTTPException(409)
            amount = Decimal(product.price) * line.quantity
            total += amount
            items.append(dict(product_id=product.id, quantity=line.quantity,
                              unit_price=product.price, subtotal=format(amount, ".2f")))
    header = dict(customer_id=data.customer_id, user_id=actor.id,
                  created_at=datetime.now(UTC), total=format(total, ".2f"))
    return db.save(key, body, header, items), True


def cancel(db: Operations, actor: Actor, identifier: int) -> Order:
    order = db.get("orders", identifier, lock=True)
    if actor.role != "admin" and actor.id != order.user_id:
        raise HTTPException(403)
    if order.status == "confirmed":
        return db.update("orders", identifier, dict(status="cancelled",
                         cancelled_at=datetime.now(UTC), cancelled_by=actor.id))
    return order
