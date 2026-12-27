"""Conferência em novo processo, sem recriar catálogo nem executar migrações."""

from decimal import Decimal

from sqlalchemy import text

from app.postgres import make_engine


def verify():
    engine = make_engine()
    with engine.connect() as connection:
        rows = connection.execute(text("""
            SELECT r.idempotency_key, o.status, o.total, count(*), sum(i.subtotal),
                   sum(i.quantity), max(i.unit_price) FILTER (WHERE product_id=1)
            FROM order_requests r JOIN orders o ON o.id=r.order_id
            JOIN order_items i ON i.order_id=o.id
            WHERE r.user_id=2 AND r.idempotency_key IN ('sample-01','sample-02')
            GROUP BY r.idempotency_key, o.status, o.total ORDER BY r.idempotency_key
        """)).all()
    engine.dispose()
    first, second = Decimal("27.70"), Decimal("31.20")
    if rows != [("sample-01", "cancelled", first, 3, first, 6, Decimal("10.25")),
                ("sample-02", "confirmed", second, 3, second, 6, Decimal("12.00"))]:
        raise AssertionError("Divergência após recriação")
    print("Reconciliação histórica:", first, second, first + second)


if __name__ == "__main__":
    verify()
