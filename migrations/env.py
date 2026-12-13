"""Configure the isolated migration using a URL from the environment."""

import os

from alembic import context
from sqlalchemy import create_engine

from models import Base


def include_object(obj, name, kind, reflected, compare_to):
    # Only these two relations belong to this migration branch.
    return kind != "table" or name in Base.metadata.tables


def run():
    url = os.environ["SPACE_MODEL_DATABASE_URL"]
    options = {"target_metadata": Base.metadata, "include_object": include_object, "compare_type": True, "compare_server_default": True}
    if context.is_offline_mode():
        context.configure(url=url, literal_binds=True, **options)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, **options)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run()
