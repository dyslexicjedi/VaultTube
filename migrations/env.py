import logging.config
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import URL, create_engine, pool

config = context.config

if config.config_file_name is not None and config.attributes.get('configure_logger', True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

logger = logging.getLogger('alembic.env')

# No SQLAlchemy models: the schema is managed as raw SQL in the migration
# revisions. target_metadata is only needed if autogenerate is used later.
target_metadata = None


def _database_url():
    """Build the SQLAlchemy URL from the app's VAULTTUBE_DB* environment
    variables (same source as database._conn_kwargs)."""
    return URL.create(
        'mariadb+mariadbconnector',
        username=os.environ['VAULTTUBE_DBUSER'],
        password=os.environ['VAULTTUBE_DBPASS'],
        host=os.environ['VAULTTUBE_DBHOST'],
        port=int(os.environ['VAULTTUBE_DBPORT']),
        database=os.environ['VAULTTUBE_DBNAME'],
    )


def run_migrations_offline():
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={'paramstyle': 'named'},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = create_engine(
        _database_url(),
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
