from alembic import context
from sqlalchemy import text
from app.config import get_settings
from app.db import Base, build_engine
from app import models  # Register application metadata for future autogeneration.

config = context.config

def application_schema_only(name, type_, parent_names):
    # Supabase-managed schemas must never be considered for autogeneration changes.
    if type_ == 'schema':
        return name == 'twinpay'
    if type_ == 'table':
        return parent_names.get('schema_name') == 'twinpay'
    return True


def run():
    settings = get_settings()
    if settings.migration_database_url is None:
        raise RuntimeError('MIGRATION_DATABASE_URL is required; runtime credentials are not used for migrations')
    engine = build_engine(settings.migration_database_url.get_secret_value())
    with engine.connect() as connection:
        with connection.begin():
            connection.execute(text('CREATE SCHEMA IF NOT EXISTS twinpay'))
            connection.execute(text('REVOKE ALL ON SCHEMA twinpay FROM PUBLIC'))
        context.configure(connection=connection, target_metadata=Base.metadata,
                          version_table_schema='twinpay', include_schemas=True, include_name=application_schema_only)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()

if context.is_offline_mode():
    raise RuntimeError('Use online migrations to bootstrap the private schema')
run()
