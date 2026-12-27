from alembic import context

from app.models import Base
from app.postgres import make_engine


def migrate(**options):
    context.configure(target_metadata=Base.metadata, **options)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    migrate(dialect_name="postgresql", literal_binds=True)
else:
    engine = make_engine()
    try:
        with engine.connect() as connection:
            migrate(connection=connection)
    finally:
        engine.dispose()
