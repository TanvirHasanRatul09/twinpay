from pathlib import Path
from functools import lru_cache
from typing import Literal
from pydantic import SecretStr, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(Path(__file__).resolve().parents[1] / '.env', Path(__file__).resolve().parents[1] / '.env.local'), extra='ignore')
    database_url: SecretStr | None = None
    migration_database_url: SecretStr | None = None
    test_database_url: SecretStr | None = None
    database_sslrootcert: str | None = None
    frontend_origin: str = 'http://localhost:5173'
    encryption_key: SecretStr | None = None
    cookie_secure: bool = True
    session_hours: int = Field(default=8, ge=1, le=24)
    company_confirmation_minutes: int = Field(default=60, ge=5, le=1440)
    mfa_enrollment_minutes: int = Field(default=10, ge=5, le=15)
    step_up_seconds: int = Field(default=300, ge=30, le=300)

    email_mode: Literal['disabled','development','smtp'] = 'disabled'
    email_public_origin: str = 'http://localhost:5173'
    email_token_minutes: int = Field(default=30, ge=5, le=120)
    email_smtp_host: str = ''
    email_smtp_port: int = Field(default=587, ge=1, le=65535)
    email_smtp_username: str = ''
    email_smtp_password: SecretStr | None = None
    email_from: str = ''
    demo_login_enabled: bool = True

    applink_mode: Literal['disabled','mock','live'] = 'disabled'
    applink_application_id: str | None = None
    applink_password: SecretStr | None = None
    applink_source_address: str | None = None
    applink_allowed_numbers: SecretStr = SecretStr('')
    applink_recipient_map: SecretStr = SecretStr('{}')
    applink_timeout_seconds: int = Field(default=10,ge=1,le=30)
    applink_max_attempts: int = Field(default=3,ge=1,le=5)
    applink_callback_enabled: bool = False
    applink_callback_cidrs: str = ''
    applink_callback_token: SecretStr | None = None
    applink_delivery_correlation: Literal['message_id','request_id'] = 'message_id'
    applink_receive_enabled: bool = False
    applink_receive_cidrs: str = ''

    @property
    def trusted_frontend_origins(self) -> list[str]:
        local = ['http://localhost:5173', 'http://127.0.0.1:5173']
        if not self.cookie_secure and self.frontend_origin in local:
            return local
        return [self.frontend_origin]

    @model_validator(mode='after')
    def secure_cookie_configuration(self):
        if not self.cookie_secure and self.frontend_origin not in ('http://localhost:5173', 'http://127.0.0.1:5173'):
            raise ValueError('Insecure cookies are restricted to loopback development')
        from urllib.parse import urlsplit
        origin = urlsplit(self.email_public_origin)
        if (origin.scheme not in ('https', 'http') or not origin.hostname or origin.username or origin.password
            or origin.path or origin.query or origin.fragment
            or (origin.scheme == 'http' and origin.hostname not in ('localhost','127.0.0.1'))):
            raise ValueError('EMAIL_PUBLIC_ORIGIN must be an HTTPS origin (loopback HTTP allowed)')
        return self

@lru_cache
def get_settings() -> Settings:
    return Settings()
