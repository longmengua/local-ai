from typing import Annotated, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EAEP_", env_file=".env")
    mode: Literal["OFFLINE"] = "OFFLINE"
    provider: Literal["ollama"] = "ollama"
    timeout: Annotated[float, Field(gt=0, le=600)] = 120
    concurrency: Annotated[int, Field(ge=1, le=8)] = 1
