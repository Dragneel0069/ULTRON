"""Alembic environment supporting isolated ULTRON Core and Lab databases."""

from logging.config import fileConfig

from alembic import context

from ultron_common.config import get_settings
from ultron_storage import models as _models  # noqa: F401
from ultron_storage.db import CoreBase, LabBase, create_ultron_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def _selected_scopes() -> list[tuple[str, str, object]]:
    settings = get_settings()
    x_args = context.get_x_argument(as_dictionary=True)
    requested = str(x_args.get("db", "all")).lower()

    core_url = x_args.get("core_url") or settings.core_database_url
    lab_url = x_args.get("lab_url") or settings.lab_database_url

    if requested == "core":
        return [("core", core_url, CoreBase.metadata)]
    if requested == "lab":
        return [("lab", lab_url, LabBase.metadata)]
    return [
        ("core", core_url, CoreBase.metadata),
        ("lab", lab_url, LabBase.metadata),
    ]


def run_migrations_offline() -> None:
    for scope, url, target_metadata in _selected_scopes():
        config.attributes["ultron_db_scope"] = scope
        context.configure(
            url=url,
            target_metadata=target_metadata,  # type: ignore[arg-type]
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
            version_table=f"alembic_version_{scope}",
        )
        with context.begin_transaction():
            context.run_migrations()


def run_migrations_online() -> None:
    for scope, url, target_metadata in _selected_scopes():
        config.attributes["ultron_db_scope"] = scope
        engine = create_ultron_engine(url)
        try:
            with engine.connect() as connection:
                context.configure(
                    connection=connection,
                    target_metadata=target_metadata,  # type: ignore[arg-type]
                    version_table=f"alembic_version_{scope}",
                    render_as_batch=url.startswith("sqlite"),
                )
                with context.begin_transaction():
                    context.run_migrations()
        finally:
            engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
