from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from competitions.importers.schemas import CanonicalEditionImport


class BaseDrawProvider(ABC):
    """Abstract base class separating source extraction from DB persistence."""

    name: str = ""

    @abstractmethod
    def load(
        self,
        source: str | Path | dict | list[list[Any]],
        **kwargs,
    ) -> CanonicalEditionImport:
        """Extract and validate a source payload into CanonicalEditionImport."""


_REGISTRY: dict[str, type[BaseDrawProvider]] = {}


def register_provider(provider_cls: type[BaseDrawProvider]) -> type[BaseDrawProvider]:
    if not provider_cls.name:
        raise ValueError(f"Provider {provider_cls.__name__} must define a non-empty name.")
    _REGISTRY[provider_cls.name] = provider_cls
    return provider_cls


def get_provider(name: str) -> BaseDrawProvider:
    key = (name or "").strip().lower()
    if key not in _REGISTRY:
        available = ", ".join(sorted(_REGISTRY.keys()))
        raise KeyError(f"Unknown draw provider {name!r}. Available: {available}")
    return _REGISTRY[key]()


def list_providers() -> list[str]:
    return sorted(_REGISTRY.keys())
