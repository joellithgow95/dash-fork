"""The models a conversation can run on besides the default one."""

import os
from collections.abc import Mapping
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_MODEL = "default"


class ModelChoice(BaseModel):
    """A Pydantic AI model name, or a model at an OpenAI-compatible endpoint when a URL is set."""

    model_config = ConfigDict(extra="forbid")

    api_key_env: str = ""
    base_url: str = ""
    id: str = Field(min_length=1)
    label: str = ""
    model: str = Field(min_length=1)

    @model_validator(mode="after")
    def check(self) -> Self:
        """Raise ValueError if the choice names a key but no endpoint to send it to."""
        if self.api_key_env and not self.base_url:
            raise ValueError("api_key_env needs a base_url")
        return self

    @property
    def title(self) -> str:
        """Return the name to show for this choice."""
        return self.label or self.id

    def api_key(self, env: Mapping[str, str] = os.environ) -> str:
        """Return the key this choice names, or an empty string if it needs none."""
        if not self.api_key_env:
            return ""
        key = env.get(self.api_key_env)
        if key is None:
            raise RuntimeError(f"{self.api_key_env} is not set, and model {self.id} needs it.")
        return key


class ModelCatalog(BaseModel):
    """Every model a conversation can choose, besides the default."""

    choices: list[ModelChoice] = []

    @model_validator(mode="after")
    def check(self) -> Self:
        """Raise ValueError if an id repeats or takes the name of the default."""
        ids = [choice.id for choice in self.choices]
        if len(set(ids)) != len(ids):
            raise ValueError("model ids must be unique")
        if DEFAULT_MODEL in ids:
            raise ValueError(f"{DEFAULT_MODEL} is the id of the default model")
        return self

    @classmethod
    def parse(cls, text: str) -> Self:
        """Return the catalog written as the given JSON object, or the empty catalog."""
        return cls.model_validate_json(text) if text.strip() else cls()

    def holds(self, model_id: str) -> bool:
        """Return True if the catalog has a model with the given id."""
        return any(choice.id == model_id for choice in self.choices)

    def listing(self) -> list[dict[str, str]]:
        """Return the default and every choice as the id and name a person picks by."""
        return [
            {"id": DEFAULT_MODEL, "label": "Default"},
            *({"id": c.id, "label": c.title} for c in self.choices),
        ]
