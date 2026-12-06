from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "AVCO"
    environment: str = "development"
    database_url: str = "sqlite:///./avco.db"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_timeout_seconds: int = 600
    ollama_num_predict: int = 1200
    ollama_num_ctx: int = 8192
    ollama_keep_alive: str = "30m"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    default_provider: str = "auto"
    max_agent_steps: int = 5
    video_artifacts_dir: str = "data/videos"
    video_width: int = 1280
    video_height: int = 720
    video_fps: int = 24
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
