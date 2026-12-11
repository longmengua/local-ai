from typing import Annotated, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """從 LOCAL_AI_ 環境變數或專案 .env 取得 Gateway 設定。"""

    model_config = SettingsConfigDict(
        env_prefix="LOCAL_AI_", env_file=".env", env_file_encoding="utf-8-sig", extra="ignore"
    )
    # Literal 在設定載入時拒絕尚未實作的模式或 Provider。
    mode: Literal["OFFLINE"] = "OFFLINE"
    provider: Literal["ollama"] = "ollama"
    timeout: Annotated[float, Field(gt=0, le=600)] = 120
    concurrency: Annotated[int, Field(ge=1, le=8)] = 1
