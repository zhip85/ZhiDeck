import ipaddress
from uuid import UUID

from pydantic import HttpUrl, SecretStr, TypeAdapter, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = (
        "postgresql+psycopg://beework:beework_local_only@localhost:5432/beework"
    )
    valkey_url: str = "redis://localhost:6379/0"
    # Shared secret the TLS-terminating reverse proxy sends with the client certificate it verified (T-203/BC-01-A, 055 A01).
    # Empty = the device handshake is switched off (503): the certificate is never taken from the request body.
    device_proxy_token: str = ""
    auth_secret: str = "local-only-change-this-secret-before-deploying"
    model_credentials_secret: str = "local-only-model-credentials-secret"
    auth_cookie_secure: bool = False
    # PRD PLT-052 asks for a second platform admin to review suspend / delete. Switched off by decision (2026-11-09):
    # lifecycle changes apply directly. Set TENANT_LIFECYCLE_REVIEW=true to bring the review back.
    tenant_lifecycle_review: bool = False
    # PII / safety detectors (T-055). Both are optional: an unconfigured detector is reported as such and fails open.
    presidio_analyzer_url: str = ""  # e.g. http://presidio-analyzer:3000 (compose profile `pii`)
    presidio_language: str = "en"
    safety_judge_model: str = ""  # a LiteLLM model alias used by LLM-judge rules
    safety_judge_timeout_seconds: float = 1.5
    # PLT-071: adding, switching off or retiring an enforced platform PII / baseline rule needs a second administrator.
    platform_rule_review: bool = True
    # T-071: tool calls (MCP, API plugins, flow connections) only reach public https hosts. Local development may allow
    # http and loopback / private addresses with ALLOW_INSECURE_TOOL_URLS=true; never switch it on in production.
    allow_insecure_tool_urls: bool = False
    # T-124 private deployment switches (NFR-018). With multi-tenancy off the platform tenant module answers 404 and one
    # fixed tenant is bootstrapped; with billing off plans, subscriptions and billing answer 404. MCP stdio is only
    # available in private deployments (PRD 8.3#15).
    multi_tenant_enabled: bool = True
    billing_enabled: bool = True
    mcp_stdio_enabled: bool = False
    single_tenant_name: str = "BeeWork"
    single_tenant_slug: str = "default"
    # Explicit internal networks (comma-separated CIDRs) private deployments may reach for tools and LDAP; empty = none.
    internal_network_allowlist: str = ""
    # White-label custom domains (T-124): the host name tenants point a CNAME at (e.g. "console.beework.ai"). Verification
    # compares the custom domain's resolved addresses with this target's; empty = verification cannot run.
    custom_domain_target: str = ""
    # T-165: the platform default policy of a tool call (an entry of the capability registry overrides it). Retrying is off by default.
    tool_timeout_ms: int = 30000
    tool_max_attempts: int = 1
    tool_backoff_ms: int = 0
    tool_retry_on: str = "network,timeout,5xx,429"
    tool_breaker_failures: int = 5  # consecutive failures that open the circuit of a tool
    tool_breaker_window_seconds: int = 120  # failures further apart than this do not add up
    tool_breaker_open_seconds: int = 30  # how long an open circuit refuses calls before one probe is let through
    app_origin: str = "http://localhost:5173"
    help_center_url: str = ""
    bootstrap_tenant_name: str = "Acme 科技"
    bootstrap_tenant_slug: str = "acme"
    bootstrap_admin_email: str = "admin@beework.dev"
    bootstrap_admin_name: str = "Olivia Lin"
    bootstrap_admin_password: str = "Beework-Dev-2026!"
    bootstrap_platform_admin_email: str = "platform@beework.dev"
    bootstrap_platform_admin_name: str = "BeeWork Platform Admin"
    bootstrap_platform_admin_password: str = "BeeWork-Platform-2026!"
    # Second platform admin so dual-review operations (PLT-052) can be exercised locally.
    bootstrap_platform_reviewer_email: str = "reviewer@beework.dev"
    bootstrap_platform_reviewer_name: str = "BeeWork Platform Reviewer"
    bootstrap_platform_reviewer_password: str = "BeeWork-Reviewer-2026!"
    environment: str = "development"
    # Public base URL of this API as seen by browsers (embed code, widget script); empty = derive it from the request.
    public_api_url: str = ""
    # Session lifetime and idle timeout (T-004); the tenant-level setting arrives with T-093. 15 minutes – 7 days.
    session_max_minutes: int = 720
    session_idle_minutes: int = 120
    # Third-party engines are integrated over their HTTP APIs; empty URL = not configured.
    devauto_tenant_id: UUID | None = None
    devauto_snapshot_url: str = ""
    toa_base_url: str = ""
    toa_tenant_bindings: SecretStr = SecretStr("")
    litellm_base_url: str = ""
    litellm_master_key: str = ""
    # Which engine new knowledge bases use: "dify" (the default) or "ragflow" (optional, unverified); each knowledge base remembers its own.
    knowledge_engine: str = "dify"
    ragflow_base_url: str = ""
    ragflow_api_key: str = ""
    dify_base_url: str = ""  # includes /v1, e.g. https://api.dify.ai/v1
    dify_api_key: str = ""
    langfuse_host: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    trace_slow_ms: int = 5000  # a run slower than this is marked "slow" in the call-trace list (T-084)
    quality_prompt: str = ""  # T-080: the prompt that judges a conversation (empty: the built-in one); replaceable without code
    quality_weights: str = "1,1,1"  # weights of understanding, grounded, resolved
    platform_admin_require_mfa: bool = False  # T-093: when on, platform administrators must enrol in two-step sign-in
    notification_daily_hour_utc: int = 1  # the hour (UTC) at which daily notification digests go out; 01:00 UTC is 09:00 in China
    # Outbound mail (T-008). Transport "smtp" delivers via SMTP (Mailpit in development); "console"
    # only logs a masked line (handy for tests and bare local runs). Empty SMTP_USER = no auth.
    mail_transport: str = "console"  # "smtp" or "console"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = False  # STARTTLS on the submission port (587)
    smtp_use_ssl: bool = False  # implicit TLS (465)
    # RFC 5322 From header, e.g. "BeeWork <no-reply@beework.local>".
    mail_from: str = "BeeWork <no-reply@beework.local>"
    # Where uploaded knowledge files are kept (a volume shared by the API and the Worker); see file_store.py.
    file_storage_dir: str = "/data/uploads"
    # Object store (T-121): "local" keeps files under file_storage_dir; "s3" uses any S3-compatible service
    # (Aliyun OSS, Tencent COS, AWS S3 ...). The secret key is read from the environment only.
    # Envelope encryption (T-120): "local" wraps data keys with master keys from the environment (development, small
    # installs); "vault_transit" asks a HashiCorp Vault / OpenBao Transit engine. KMS_LOCAL_KEYS is "version:secret"
    # pairs, newest wins ("2:new-secret,1:old-secret"); empty = version 1 derived from MODEL_CREDENTIALS_SECRET.
    kms_provider: str = "local"
    kms_local_keys: str = ""
    vault_addr: str = ""
    vault_token: str = ""
    vault_transit_key: str = "beework"
    object_store: str = "local"
    s3_endpoint_url: str = ""
    s3_bucket: str = ""
    s3_region: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_addressing_style: str = "virtual"  # "virtual" (OSS/COS) or "path" (MinIO-like)
    signed_url_ttl_seconds: int = 300
    # Upload malware scan (T-121): "off", or "clamav" via clamd. When the scanner is unreachable, "block" keeps the
    # file waiting (production default); "skip" lets it through and marks it skipped (development default).
    malware_scanner: str = "off"
    clamd_host: str = "clamav"
    clamd_port: int = 3310
    scan_unavailable: str = "skip"
    allow_unscanned_portal_attachments: bool = False
    # The region this deployment serves; stamped on health probes (T-123) and later on regional views (T-131).
    region: str = "cn-beijing"
    # How long finished background jobs stay in the queue table before the daily cleanup removes them.
    jobs_keep_succeeded_days: int = 3
    jobs_keep_dead_days: int = 30
    # Observability (T-123). Logs are JSON by default; "text" is easier to read in a terminal.
    log_format: str = "json"
    log_level: str = "INFO"
    # /metrics is served by the API; the Worker serves its own on worker_metrics_port (0 = off). Keep both on an
    # internal network, or set metrics_token so a scraper must send "Authorization: Bearer <token>".
    metrics_enabled: bool = True
    metrics_token: str = ""
    metrics_tenant_label_limit: int = 50
    worker_metrics_port: int = 9101
    integration_timeout_seconds: float = 10.0
    model_call_timeout_seconds: float = 60.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("help_center_url")
    @classmethod
    def validate_help_center_url(cls, value: str) -> str:
        value = value.strip()
        if value:
            url = TypeAdapter(HttpUrl).validate_python(value)
            if url.username or url.password:
                raise ValueError("HELP_CENTER_URL cannot contain credentials")
        return value

    @field_validator("internal_network_allowlist")
    @classmethod
    def validate_internal_networks(cls, value: str) -> str:
        for raw in value.replace(";", ",").split(","):
            raw = raw.strip()
            if not raw:
                continue
            try:
                ipaddress.ip_network(raw, strict=False)
            except ValueError as exc:
                raise ValueError(f"INTERNAL_NETWORK_ALLOWLIST contains an invalid network: {raw}") from exc
        return value

    @model_validator(mode="after")
    def validate_deployment_mode(self) -> "Settings":
        if not self.single_tenant_slug.strip():
            raise ValueError("SINGLE_TENANT_SLUG cannot be blank")
        if not self.multi_tenant_enabled:
            # The fixed tenant needs a real administrator; reuse the tenant bootstrap credentials.
            if not self.bootstrap_admin_email.strip():
                raise ValueError("BOOTSTRAP_ADMIN_EMAIL is required when MULTI_TENANT_ENABLED is false")
            if self.environment != "development" and (
                len(self.bootstrap_admin_password) < 12
                or self.bootstrap_admin_password == "Beework-Dev-2026!"
            ):
                raise ValueError(
                    "BOOTSTRAP_ADMIN_PASSWORD must be a non-default password of at least 12 characters "
                    "when MULTI_TENANT_ENABLED is false outside development"
                )
        return self

    @model_validator(mode="after")
    def validate_production_auth(self) -> "Settings":
        for name in ("session_max_minutes", "session_idle_minutes"):
            if not 15 <= getattr(self, name) <= 7 * 24 * 60:
                raise ValueError(f"{name.upper()} must be between 15 minutes and 7 days")
        if (
            self.bootstrap_admin_email.strip().lower()
            == self.bootstrap_platform_admin_email.strip().lower()
        ):
            raise ValueError("Tenant and platform bootstrap administrators must be different accounts")
        if self.environment != "development":
            production_secrets = {
                "AUTH_SECRET": self.auth_secret,
                "MODEL_CREDENTIALS_SECRET": self.model_credentials_secret,
                "BOOTSTRAP_PLATFORM_ADMIN_PASSWORD": self.bootstrap_platform_admin_password,
                "LITELLM_MASTER_KEY": self.litellm_master_key,
                "METRICS_TOKEN": self.metrics_token,
            }
            placeholders = [
                name
                for name, value in production_secrets.items()
                if "CHANGE_ME" in value.upper()
            ]
            if placeholders:
                raise ValueError(
                    "Production secrets still contain placeholders: " + ", ".join(placeholders)
                )
            if (
                len(self.auth_secret) < 32
                or self.auth_secret == "local-only-change-this-secret-before-deploying"
            ):
                raise ValueError("AUTH_SECRET must be at least 32 characters outside development")
            if self.device_proxy_token and len(self.device_proxy_token) < 32:
                raise ValueError("DEVICE_PROXY_TOKEN must be at least 32 characters when set")
            if not self.auth_cookie_secure:
                raise ValueError("AUTH_COOKIE_SECURE must be true outside development")
            if not self.app_origin.startswith("https://"):
                raise ValueError("APP_ORIGIN must use HTTPS outside development")
            if (
                len(self.model_credentials_secret) < 32
                or self.model_credentials_secret == "local-only-model-credentials-secret"
            ):
                raise ValueError(
                    "MODEL_CREDENTIALS_SECRET must be at least 32 characters outside development"
                )
            if (
                len(self.bootstrap_platform_admin_password) < 12
                or self.bootstrap_platform_admin_password == "BeeWork-Platform-2026!"
            ):
                raise ValueError(
                    "BOOTSTRAP_PLATFORM_ADMIN_PASSWORD must be a non-default password of at least 12 characters outside development"
                )
        return self


    def origin_allowed(self, origin: str | None) -> bool:
        """Whether a request's ``Origin`` is this application's. In development the loopback names are interchangeable
        (``localhost``, ``127.0.0.1``, ``[::1]``): opening the app by one of them must not break every write."""
        if not origin:
            return True
        origin, expected = origin.rstrip("/").lower(), self.app_origin.rstrip("/").lower()
        if origin == expected:
            return True
        if self.environment != "development":
            return False
        loopback = ("localhost", "127.0.0.1", "[::1]")
        scheme, _, rest = expected.partition("://")
        host, _, port = rest.partition(":")
        if host not in loopback:
            return False
        return any(origin == f"{scheme}://{name}{':' + port if port else ''}" for name in loopback)


settings = Settings()
