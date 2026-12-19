"""Configuration from environment variables, with optional .env file for local development.

Secrets never live in code or in the repository. In production they come from a
secret manager or platform environment settings.
"""
import os
from pathlib import Path


class ConfigError(Exception):
    pass


def load_dotenv(path=".env"):
    """Load KEY=VALUE lines into os.environ without overriding existing values."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class Config:
    def __init__(self, env=None):
        self.env = env if env is not None else os.environ

    def get(self, key, default=None):
        return self.env.get(key, default)

    def require(self, *keys):
        missing = [k for k in keys if not self.env.get(k)]
        if missing:
            raise ConfigError("Missing required settings: " + ", ".join(missing))
        return {k: self.env[k] for k in keys}

    def flag(self, key, default=False):
        v = self.env.get(key)
        if v is None or not v.strip():  # blank (e.g. copied from .env.example) means "use the default"
            return default
        return v.strip().lower() in {"1", "true", "yes", "on"}
