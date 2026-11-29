"""Provider registry for dependency injection and testing."""

from __future__ import annotations

from .base import ProviderAdapter, ProviderError
from .petlibro_lite import PetLibroLiteAdapter
from .petlibro_new import PetLibroNewAdapter


class ProviderRegistry:
    """Holds singleton adapter instances keyed by provider identifier."""

    def __init__(
        self,
        *,
        lite_adapter: ProviderAdapter | None = None,
        new_adapter: ProviderAdapter | None = None,
    ) -> None:
        self._adapters: dict[str, ProviderAdapter] = {
            "petlibro_lite": lite_adapter or PetLibroLiteAdapter(),
            "petlibro_new": new_adapter or PetLibroNewAdapter(),
        }

    def get(self, provider: str) -> ProviderAdapter:
        adapter = self._adapters.get(provider)
        if adapter is None:
            raise ProviderError(f"Unsupported provider: {provider!r}")
        return adapter

    def register(self, provider: str, adapter: ProviderAdapter) -> None:
        self._adapters[provider] = adapter


default_registry = ProviderRegistry()
