import base64
import hashlib
import hmac
import secrets
import struct
import time
from cryptography.fernet import Fernet
from app.config import get_settings

def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=128*1024*1024)
    return 'scrypt$' + salt.hex() + '$' + digest.hex()

def verify_password(password: str, encoded: str) -> bool:
    try:
        kind, salt, expected = encoded.split('$')
        if kind != 'scrypt': return False
        value = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1, maxmem=128*1024*1024)
        return hmac.compare_digest(value.hex(), expected)
    except (ValueError, TypeError):
        return False

def cipher():
    key = get_settings().encryption_key
    if key is None:
        raise RuntimeError('ENCRYPTION_KEY must be provisioned privately')
    return Fernet(key.get_secret_value().encode())

def digest(value: str):
    return hashlib.sha256(value.encode()).hexdigest()

def csrf_token(session_token: str):
    key = get_settings().encryption_key
    if key is None: raise RuntimeError('Encryption key missing')
    return hmac.new(key.get_secret_value().encode(), ('csrf:' + session_token).encode(), hashlib.sha256).hexdigest()

def totp(secret: str, step: int):
    key = base64.b32decode(secret, casefold=True)
    data = hmac.new(key, struct.pack('>Q', step), hashlib.sha1).digest()
    offset = data[-1] & 15
    number = (struct.unpack('>I', data[offset:offset+4])[0] & 0x7fffffff) % 1000000
    return f'{number:06d}'

def verify_totp(secret: str, code: str, previous: int, timestamp: float | None = None):
    step = int((time.time() if timestamp is None else timestamp) // 30)
    for candidate in (step, step-1, step+1):
        if candidate > previous and hmac.compare_digest(totp(secret, candidate), code):
            return candidate
    return None
