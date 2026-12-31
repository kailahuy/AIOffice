from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "AVCO"
    environment: str = "development"
    database_url: str = "sqlite:///./avco.db"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout_seconds: int = 600
    ollama_num_predict: int = 1800
    ollama_num_ctx: int = 8192
    ollama_keep_alive: str = "30m"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    default_provider: str = "auto"
    max_agent_steps: int = 8
    redis_dsn: str = "redis://localhost:6379/0"
    video_artifacts_dir: str = "data/videos"
    workspaces_dir: str = "data/workspaces"
    uploads_dir: str = "data/uploads"
    workspace_sandbox_mode: str = "host"
    workspace_memory_mb: int = 2048
    workspace_cpu_count: int = 2
    workspace_node_image: str = "node:22-bookworm"
    workspace_python_image: str = "python:3.12-slim"
    rate_limit_requests_per_minute: int = 600
    auth_mode: str = "disabled"
    auth_api_keys: str = ""
    auth_oidc_issuer: str = ""
    auth_oidc_audience: str = ""
    auth_oidc_jwks_url: str = ""
    auth_oidc_algorithms: str = "RS256"
    auth_oidc_tenant_claim: str = "tenant_id"
    auth_oidc_role_claim: str = "role"
    monthly_job_quota: int = 1000
    local_secret_master_key: str = ""
    mock_currency: str = "VND"
    mock_job_unit_cost: int = 1000
    lottery_history_max_draws: int = 520
    toolchain_bootstrap_mode: str = "ask"
    toolchain_install_timeout_seconds: int = 1800
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
