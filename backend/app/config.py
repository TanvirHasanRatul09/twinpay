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
    step_up_seconds: int = Field(default=300, ge=30, le=300)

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
        return self

@lru_cache
def get_settings() -> Settings:
    return Settings()
