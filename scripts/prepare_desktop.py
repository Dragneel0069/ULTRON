"""Initialize or migrate local desktop storage without replacing trading history."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from scripts.seed_fixtures import seed_all
from ultron_common.config import get_settings
from ultron_storage.db import CoreBase, LabBase, StorageEngines


def prepare_storage() -> None:
    settings = get_settings()
    urls = (settings.core_database_url, settings.lab_database_url)
    if any(not url.startswith("sqlite:///") or url.endswith(":memory:") for url in urls):
        raise RuntimeError("Desktop automatic setup requires local SQLite databases")
    if urls[0] == urls[1]:
        raise RuntimeError("Core and Lab require separate databases")

    config = Config(str(Path("alembic.ini").resolve()))
    scripts = ScriptDirectory.from_config(config)
    head = scripts.get_current_head()
    engines = StorageEngines(*urls)
    try:
        for scope, engine, metadata in (
            ("core", engines.core_engine, CoreBase.metadata),
            ("lab", engines.lab_engine, LabBase.metadata),
        ):
            inspector = inspect(engine)
            tables = set(inspector.get_table_names())
            version_table = f"alembic_version_{scope}"
            config.cmd_opts = type("AlembicOptions", (), {"x": [f"db={scope}"]})()
            if version_table in tables:
                with engine.connect() as connection:
                    version = connection.execute(text(f"SELECT version_num FROM {version_table}")).scalar()
                if version == head:
                    continue
                command.upgrade(config, "head")
            elif not tables:
                command.upgrade(config, "head")
            else:
                # Older desktop builds could create the latest ORM schema directly.
                # Stamp only a fully matching schema, without altering existing records.
                expected = set(metadata.tables)
                if not expected.issubset(tables) or any(
                    {column["name"] for column in inspector.get_columns(name)}
                    != {column.name for column in metadata.tables[name].columns}
                    for name in expected
                ):
                    raise RuntimeError(
                        f"Unversioned {scope} database has an incompatible schema; preserve it for migration"
                    )
                command.stamp(config, "head")
        with engines.core_engine.connect() as connection:
            datasets = connection.execute(text("SELECT COUNT(*) FROM datasets")).scalar()
            orders = connection.execute(text("SELECT COUNT(*) FROM orders")).scalar()
            positions = connection.execute(text("SELECT COUNT(*) FROM positions")).scalar()
        if not datasets:
            if orders or positions:
                raise RuntimeError("Existing trading records require manual fixture data recovery")
            seed_all()
    finally:
        engines.dispose()


if __name__ == "__main__":
    prepare_storage()
