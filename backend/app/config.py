"""Application configuration via pydantic-settings.

Reads from environment variables and optional .env file.
"""

from pydantic_settings import BaseSettings


def parse_cors_origins(origins: str) -> list[str]:
    """Parse CORS origins from comma-separated string or '*'."""
    if origins == "*":
        return ["*"]
    return [o.strip() for o in origins.split(",") if o.strip()]


class Settings(BaseSettings):
    """Centralized configuration with type validation and .env support."""

    # Application
    APP_VERSION: str = "1.0.0"

    # Database
    DB_PATH: str = "data/sync.db"

    # Logging
    LOG_LEVEL: str = "INFO"

    # Sync engine
    SKOPEO_PATH: str = "skopeo"
    DEFAULT_RETRY_COUNT: int = 3
    SYNC_TIMEOUT: int = 3600  # 1 hour default

    # Skopeo enhanced options (1.17+)
    IMAGE_PARALLEL_COPIES: int = 3  # Parallel layer copies

    # Global proxy: leave empty to use system proxy (HTTP_PROXY/HTTPS_PROXY from environment).
    # In K8s, set these as environment variables on the Deployment instead.

    # Webhook notification
    WEBHOOK_URL: str = ""
    WEBHOOK_TIMEOUT: int = 10

    # Registry authentication (mounted as files in K8s secrets)
    REGISTRY_AUTH_FILE: str = "/etc/skopeo/auth.json"

    # Server
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # CORS (comma-separated origins or "*")
    CORS_ORIGINS: str = "*"

    # Security
    RATE_LIMIT_REQUESTS_PER_MINUTE: int = 600

    @property
    def cors_origins_list(self) -> list[str]:
        """Return CORS origins as a parsed list."""
        return parse_cors_origins(self.CORS_ORIGINS)

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
