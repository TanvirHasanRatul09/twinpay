from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_liveness():
    assert client.get('/api/v1/health/live').json()['status'] == 'ok'

def test_missing_database_is_not_ready(monkeypatch):
    from app.config import Settings
    monkeypatch.setattr('app.main.get_settings', lambda: Settings(_env_file=None, database_url=None))
    response = client.get('/api/v1/health/ready')
    assert response.status_code == 503
    assert response.json()['database'] == 'not_configured'

def test_database_error_does_not_expose_credentials(monkeypatch):
    from app.config import Settings
    monkeypatch.setattr('app.main.get_settings', lambda: Settings(_env_file=None, database_url='postgresql://private:secret@host/db'))
    def fail():
        raise RuntimeError('private secret host')
    monkeypatch.setattr('app.main.get_engine', fail)
    response = client.get('/api/v1/health/ready')
    assert response.status_code == 503
    assert 'secret' not in response.text
