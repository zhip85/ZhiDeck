import os
from logging.config import fileConfig

from alembic import context
from alembic.util import CommandError
from sqlalchemy import engine_from_config, pool

from zhideck.config import settings
from zhideck.models import Base

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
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
        )
        with context.begin_transaction():
            context.run_migrations()


# The released 0051 revision still reads the old name. An explicitly empty new value disables confirmation.
legacy_confirmation = os.getenv("BEEWORK_DROP_FLOW_CANVAS")
new_confirmation = os.getenv("ZHIDECK_DROP_FLOW_CANVAS")
if new_confirmation is not None:
    os.environ["BEEWORK_DROP_FLOW_CANVAS"] = new_confirmation
try:
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()
except RuntimeError as exc:
    if "BEEWORK_DROP_FLOW_CANVAS=1" not in str(exc):
        raise
    raise CommandError(str(exc).replace("BEEWORK_DROP_FLOW_CANVAS", "ZHIDECK_DROP_FLOW_CANVAS")) from None
finally:
    if new_confirmation is not None:
        if legacy_confirmation is None:
            os.environ.pop("BEEWORK_DROP_FLOW_CANVAS", None)
        else:
            os.environ["BEEWORK_DROP_FLOW_CANVAS"] = legacy_confirmation
