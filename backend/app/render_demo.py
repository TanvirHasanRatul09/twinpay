"""Render Free web demo: one origin for the built UI and API, no SMS traffic."""
import os
from pathlib import Path

origin = os.environ.get('RENDER_EXTERNAL_URL', '').rstrip('/')
if not origin.startswith('https://'):
    raise RuntimeError('Render HTTPS origin is required')

os.environ.setdefault('FRONTEND_ORIGIN', origin)
os.environ.setdefault('EMAIL_PUBLIC_ORIGIN', origin)
os.environ['APPLINK_MODE'] = 'disabled'
os.environ['APPLINK_RECEIVE_ENABLED'] = 'false'
os.environ['APPLINK_CALLBACK_ENABLED'] = 'false'
os.environ['EMAIL_MODE'] = 'disabled'
os.environ['DEMO_LOGIN_ENABLED'] = 'false'
os.environ['COOKIE_SECURE'] = 'true'

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.main import app

dist = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'
app.mount('/assets', StaticFiles(directory=dist / 'assets'), name='assets')

@app.get('/', include_in_schema=False)
def render_index():
    return FileResponse(dist / 'index.html')
