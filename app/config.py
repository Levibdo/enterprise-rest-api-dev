"""Configuração local sem credenciais nem dependência de banco."""

import os
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Settings:
    environment: Literal["local", "test"] = "local"

    @classmethod
    def load(cls) -> "Settings":
        value = os.getenv("API_ENV", "local")
        if value not in ("local", "test"):
            raise ValueError("API_ENV deve ser local ou test.")
        return cls(environment=value)
