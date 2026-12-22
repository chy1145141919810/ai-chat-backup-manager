"""Provider adapters and their registry."""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator

from app.adapters.base import BaseProviderAdapter
from app.adapters.chatgpt import ChatGPTAdapter
from app.adapters.claude import ClaudeAdapter
from app.adapters.gemini import GeminiAdapter
from app.adapters.mock import MockAdapter
from app.config import ENV_ENABLE_MOCK


class AdapterRegistry:
    def __init__(self, adapters: Iterable[BaseProviderAdapter]) -> None:
        self._adapters: dict[str, BaseProviderAdapter] = {}
        for adapter in adapters:
            if adapter.provider_id in self._adapters:
                raise ValueError(f"Duplicate provider: {adapter.provider_id}")
            self._adapters[adapter.provider_id] = adapter

    def __iter__(self) -> Iterator[BaseProviderAdapter]:
        return iter(self._adapters.values())

    def __contains__(self, provider: str) -> bool:
        return provider in self._adapters

    def get(self, provider: str) -> BaseProviderAdapter:
        return self._adapters[provider]

    def ids(self) -> list[str]:
        return list(self._adapters)


def default_registry() -> AdapterRegistry:
    adapters: list[BaseProviderAdapter] = [ClaudeAdapter(), ChatGPTAdapter(), GeminiAdapter()]
    if os.environ.get(ENV_ENABLE_MOCK) == "1":
        adapters.append(MockAdapter())
    return AdapterRegistry(adapters)
