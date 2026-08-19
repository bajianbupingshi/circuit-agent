from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录：保证 .env 与数据目录不依赖进程 CWD
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    llm_provider: str = "anthropic"
    llm_model: str = ""
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_base_url: str = "https://api.anthropic.com"
    openai_api_key: SecretStr = SecretStr("")
    openai_base_url: str = "https://api.openai.com/v1"

    ngspice_bin: str = "ngspice"
    spectre_bin: str = "spectre"
    spectre_mmsim_root: str = ""
    pdk_dir: str = ""
    approval_on_simulate: bool = True

    vector_store: str = "memory"
    chroma_dir: str = str(PROJECT_ROOT / "data" / "chroma")
    docs_dir: str = str(PROJECT_ROOT / "data" / "docs")
    memory_dir: str = str(PROJECT_ROOT / "data" / "memory")

    redis_url: str = ""
    gateway_port: int = Field(default=8000, ge=1, le=65535)
    rate_limit_rpm: int = Field(default=60, ge=1)

    sim_timeout_s: int = Field(default=3600, ge=1)
    max_concurrent_sims: int = Field(default=8, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
