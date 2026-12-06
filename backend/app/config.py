from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "AVCO"
    environment: str = "development"
    database_url: str = "sqlite:///./avco.db"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    default_provider: str = "auto"
    max_agent_steps: int = 5
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
