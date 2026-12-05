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
    # Default target registry prefix for the web UI's "new task" form and the
    # Agent API fallback. Set via DEFAULT_TARGET_REGISTRY env var.
    DEFAULT_TARGET_REGISTRY: str = "registry.example.com/your-project"

    # Database
    DB_PATH: str = "data/sync.db"

    # Logging
    LOG_LEVEL: str = "INFO"

    # Sync engine
    SKOPEO_PATH: str = "skopeo"
    DEFAULT_RETRY_COUNT: int = 3
    # Total budget of a SINGLE sync attempt (read output + wait for process
    # exit). Previously this was applied per output line, which made slow
    # registry links effectively unbounded (a silent large-layer transfer
    # never hit it) while app-level retries monopolized concurrency slots.
    SYNC_TIMEOUT: int = 3600  # 1 hour default
    # Per-line inactivity timeout in seconds; 0 = disabled (default).
    # Disabled by default on purpose: a slow link legitimately stays silent
    # for a long time while transferring a large layer, so killing on
    # inactivity would abort valid transfers. Enable only when you know
    # skopeo output must flow continuously.
    SYNC_INACTIVITY_TIMEOUT: int = 0
    # Pre-flight check before the real copy: run `skopeo copy --dry-run` (1.13+)
    # to verify source/destination auth and push permission in seconds. Without
    # it, a slow link can spend 25+ minutes transferring a large blob only to
    # die with `unauthorized` at the push phase, then app-level retries repeat
    # the whole transfer.
    SYNC_PREFLIGHT: bool = True
    SYNC_PREFLIGHT_TIMEOUT: int = 120  # seconds; on timeout, continue without preflight

    # Skopeo enhanced options (1.17+)
    IMAGE_PARALLEL_COPIES: int = 3  # Parallel layer copies
    # Pass skopeo's global `--debug` flag (copy + list-tags): per-request HTTP
    # traces, retry decisions and layer details land in the container log and
    # in each SyncLog's output. Verbose — enable only while diagnosing.
    SKOPEO_DEBUG: bool = False
    # Per-registry egress control (multi-NIC hosts): when set, skopeo copy gets
    # `--src-proxy` / `--dest-proxy` so traffic to that side goes through the
    # given proxy (e.g. http://10.x.x.x:8080 with a specific egress NIC/ingress).
    # Empty = no flag (system env HTTP_PROXY still applies to both sides).
    SKOPEO_SRC_PROXY: str = ""
    SKOPEO_DEST_PROXY: str = ""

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
