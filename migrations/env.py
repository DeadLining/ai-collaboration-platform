from alembic import context

from server.store import engine

with engine.begin() as c:
    context.configure(connection=c)
    with context.begin_transaction():
        context.run_migrations()
