import base64
from app.security import password_hash, verify_password, verify_totp, totp

def test_password_hash_uses_random_salts_and_rejects_wrong_password():
    first=password_hash('correct password')
    assert first != password_hash('correct password')
    assert verify_password('correct password',first)
    assert not verify_password('wrong password',first)

def test_totp_rfc6238_vector_and_replay_rejection():
    secret=base64.b32encode(b'12345678901234567890').decode()
    assert totp(secret,1)=='287082'
    assert verify_totp(secret,'287082',-1,timestamp=59)==1
    assert verify_totp(secret,'287082',1,timestamp=59) is None
    assert verify_totp(secret,'000000',-1,timestamp=59) is None

def test_remote_database_tls_is_enforced():
    from app.db import build_engine
    engine=build_engine('postgresql://user:password@example.com/db?sslmode=disable')
    args,kwargs=engine.dialect.create_connect_args(engine.url)
    # Engine connect_args override URI values; inspect final event input without connecting.
    captured={}
    from sqlalchemy import event
    @event.listens_for(engine,'do_connect')
    def capture(dialect, record, args, params):
        captured.update(params)
        raise RuntimeError('stop before network')
    import pytest
    with pytest.raises(RuntimeError): engine.connect()
    assert captured['sslmode']=='verify-full'
    engine.dispose()
