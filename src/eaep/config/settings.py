from typing import Annotated, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """從 EAEP_ 環境變數或專案 .env 取得設定並驗證型別。"""

    model_config = SettingsConfigDict(env_prefix="EAEP_", env_file=".env")
    # Literal 在設定載入時拒絕尚未實作的模式或 Provider。
    mode: Literal["OFFLINE"] = "OFFLINE"
    provider: Literal["ollama"] = "ollama"
    timeout: Annotated[float, Field(gt=0, le=600)] = 120
    concurrency: Annotated[int, Field(ge=1, le=8)] = 1
