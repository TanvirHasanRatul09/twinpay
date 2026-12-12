from functools import lru_cache
from sqlalchemy import MetaData, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase
from app.config import get_settings

class Base(DeclarativeBase):
    metadata = MetaData(schema='twinpay', naming_convention={
        'ix': 'ix_%(table_name)s_%(column_0_name)s',
        'uq': 'uq_%(table_name)s_%(column_0_name)s',
        'ck': 'ck_%(table_name)s_%(constraint_name)s',
        'fk': 'fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s',
        'pk': 'pk_%(table_name)s',
    })

def build_engine(raw_url: str):
    url = make_url(raw_url)
    if url.get_backend_name() not in ('postgres', 'postgresql'):
        raise ValueError('PostgreSQL is required')
    url = url.set(drivername='postgresql+psycopg')
    local = url.host in ('localhost', '127.0.0.1', 'postgres')
    options = dict(connect_timeout=5, options='-c statement_timeout=5000')
    if not local:
        options['sslmode'] = 'verify-full'
        cert = get_settings().database_sslrootcert
        if cert:
            options['sslrootcert'] = cert
    return create_engine(url, hide_parameters=True, pool_size=2, max_overflow=1, pool_pre_ping=True, connect_args=options)

@lru_cache
def get_engine():
    value = get_settings().database_url
    if value is None:
        raise ValueError('DATABASE_URL is not configured')
    return build_engine(value.get_secret_value())
