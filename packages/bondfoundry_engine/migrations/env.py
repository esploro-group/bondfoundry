from logging.config import fileConfig

from alembic import context
from bondfoundry.config import get_settings
from bondfoundry.models import (
    Actor,
    ActorPortfolioAccess,
    AuditEvent,
    Base,
    Curve,
    CurvePoint,
    Instrument,
    Job,
    Portfolio,
    PortfolioPolicy,
    Position,
    Report,
    ReportItem,
    Tenant,
    Trade,
)
from sqlalchemy import engine_from_config, pool

# Ensure every model is registered against Base.metadata so autogen sees them.
_ = (
    Instrument,
    Trade,
    Position,
    Curve,
    CurvePoint,
    Report,
    ReportItem,
    Job,
    Tenant,
    Actor,
    Portfolio,
    ActorPortfolioAccess,
    PortfolioPolicy,
    AuditEvent,
)

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set database URL from environment
settings = get_settings()
# Alembic runs synchronously (psycopg2); the app uses asyncpg. Accept either URL form.
config.set_main_option(
    "sqlalchemy.url",
    settings.database_url.get_secret_value().replace("postgresql+asyncpg://", "postgresql://"),
)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
