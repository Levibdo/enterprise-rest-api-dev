"""Estrutura inicial PostgreSQL 16. Revisão independente dos modelos futuros."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("""
        CREATE TABLE customers (
            code VARCHAR(32) COLLATE "C" NOT NULL,
            name VARCHAR(120) NOT NULL,
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            active BOOLEAN DEFAULT true NOT NULL,
            CONSTRAINT pk_customers PRIMARY KEY (id),
            CONSTRAINT ck_customers_positive_id CHECK (id > 0),
            CONSTRAINT ck_customers_code_format CHECK (code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'),
            CONSTRAINT ck_customers_valid_name CHECK (name = btrim(name) AND name ~ '[^[:space:]]' AND name !~ '[[:cntrl:]]'),
            CONSTRAINT uq_customers_code UNIQUE (code)
        )
    """)
    op.execute("""
        CREATE TABLE products (
            sku VARCHAR(32) COLLATE "C" NOT NULL,
            name VARCHAR(120) NOT NULL,
            price NUMERIC(12, 2) NOT NULL,
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            active BOOLEAN DEFAULT true NOT NULL,
            CONSTRAINT pk_products PRIMARY KEY (id),
            CONSTRAINT ck_products_positive_id CHECK (id > 0),
            CONSTRAINT ck_products_sku_format CHECK (sku ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'),
            CONSTRAINT ck_products_price_range CHECK (price BETWEEN 0 AND 9999999999.99),
            CONSTRAINT ck_products_valid_name CHECK (name = btrim(name) AND name ~ '[^[:space:]]' AND name !~ '[[:cntrl:]]'),
            CONSTRAINT uq_products_sku UNIQUE (sku)
        )
    """)
    op.execute("""
        CREATE TABLE users (
            username VARCHAR(40) COLLATE "C" NOT NULL,
            role VARCHAR(10) NOT NULL,
            password_hash TEXT NOT NULL,
            credential_version INTEGER DEFAULT '1' NOT NULL,
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            active BOOLEAN DEFAULT true NOT NULL,
            CONSTRAINT pk_users PRIMARY KEY (id),
            CONSTRAINT ck_users_positive_id CHECK (id > 0),
            CONSTRAINT ck_users_username_format CHECK (username ~ '^[a-z0-9_]{3,40}$'),
            CONSTRAINT ck_users_valid_role CHECK (role IN ('admin','seller','consultant')),
            CONSTRAINT ck_users_hash_present CHECK (btrim(password_hash) <> ''),
            CONSTRAINT ck_users_positive_version CHECK (credential_version > 0),
            CONSTRAINT uq_users_username UNIQUE (username)
        )
    """)
    op.execute("""
        CREATE TABLE orders (
            customer_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            status VARCHAR(9) DEFAULT 'confirmed' NOT NULL,
            cancelled_at TIMESTAMP WITH TIME ZONE,
            cancelled_by BIGINT,
            total NUMERIC(18, 2) NOT NULL,
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            CONSTRAINT pk_orders PRIMARY KEY (id),
            CONSTRAINT ck_orders_positive_id CHECK (id > 0),
            CONSTRAINT uq_orders_id_user_id UNIQUE (id, user_id),
            CONSTRAINT ck_orders_total_range CHECK (total BETWEEN 0 AND 9999999999999999.99),
            CONSTRAINT ck_orders_cancellation CHECK ((status = 'confirmed' AND cancelled_at IS NULL AND cancelled_by IS NULL) OR (status = 'cancelled' AND cancelled_at IS NOT NULL AND cancelled_by IS NOT NULL AND cancelled_at >= created_at)),
            CONSTRAINT fk_orders_customer_id FOREIGN KEY(customer_id) REFERENCES customers (id),
            CONSTRAINT fk_orders_user_id FOREIGN KEY(user_id) REFERENCES users (id),
            CONSTRAINT fk_orders_cancelled_by FOREIGN KEY(cancelled_by) REFERENCES users (id)
        )
    """)
    op.execute("""
        CREATE INDEX ix_orders_created_at ON orders (created_at)
    """)
    op.execute("""
        CREATE INDEX ix_orders_customer_id ON orders (customer_id)
    """)
    op.execute("""
        CREATE INDEX ix_orders_user_id ON orders (user_id)
    """)
    op.execute("""
        CREATE TABLE order_items (
            order_id BIGINT NOT NULL,
            product_id BIGINT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price NUMERIC(12, 2) NOT NULL,
            subtotal NUMERIC(16, 2) NOT NULL,
            CONSTRAINT pk_order_items PRIMARY KEY (order_id, product_id),
            CONSTRAINT ck_order_items_quantity_range CHECK (quantity BETWEEN 1 AND 9999),
            CONSTRAINT ck_order_items_price_range CHECK (unit_price BETWEEN 0 AND 9999999999.99),
            CONSTRAINT ck_order_items_subtotal_exact CHECK (subtotal = quantity * unit_price),
            CONSTRAINT fk_order_items_order_id FOREIGN KEY(order_id) REFERENCES orders (id),
            CONSTRAINT fk_order_items_product_id FOREIGN KEY(product_id) REFERENCES products (id)
        )
    """)
    op.execute("""
        CREATE INDEX ix_order_items_product_id ON order_items (product_id)
    """)
    op.execute("""
        CREATE TABLE order_requests (
            user_id BIGINT NOT NULL,
            idempotency_key VARCHAR(64) COLLATE "C" NOT NULL,
            canonical_body JSONB NOT NULL,
            order_id BIGINT,
            CONSTRAINT pk_order_requests PRIMARY KEY (user_id, idempotency_key),
            CONSTRAINT fk_order_requests_order_id_user_id FOREIGN KEY(order_id, user_id) REFERENCES orders (id, user_id),
            CONSTRAINT ck_order_requests_key_format CHECK (idempotency_key ~ '^[A-Za-z0-9_-]{8,64}$'),
            CONSTRAINT ck_order_requests_body_object CHECK (jsonb_typeof(canonical_body) = 'object'),
            CONSTRAINT fk_order_requests_user_id FOREIGN KEY(user_id) REFERENCES users (id),
            CONSTRAINT uq_order_requests_order_id UNIQUE (order_id)
        )
    """)


    op.execute("GRANT SELECT, INSERT, UPDATE ON customers, products, orders, order_requests TO commerce_app")
    op.execute("GRANT SELECT, INSERT ON order_items TO commerce_app")
    op.execute("GRANT SELECT (id, active, role) ON users TO commerce_app")


def downgrade():
    op.drop_table("order_requests")
    op.drop_table("order_items")
    op.drop_table("orders")
    op.drop_table("users")
    op.drop_table("products")
    op.drop_table("customers")
