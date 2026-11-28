import json
from pathlib import Path
from typing import Any

from competitions.importers.providers.base import BaseDrawProvider, register_provider
from competitions.importers.schemas import (
    CanonicalDrawImport,
    CanonicalEditionImport,
)


@register_provider
class CanonicalJSONProvider(BaseDrawProvider):
    """
    Loads canonical JSON matching either CanonicalEditionImport (multi-draw)
    or CanonicalDrawImport (single-draw, ideal for LLM-extracted screenshots/PDFs).
    """

    name = "json"

    def load(
        self,
        source: str | Path | dict | list[list[Any]],
        **kwargs,
    ) -> CanonicalEditionImport:
        if isinstance(source, dict):
            raw = source
        elif isinstance(source, Path):
            raw = json.loads(source.read_text(encoding="utf-8"))
        elif isinstance(source, str):
            stripped = source.strip()
            if stripped.startswith("{"):
                raw = json.loads(stripped)
            else:
                path = Path(source)
                raw = json.loads(path.read_text(encoding="utf-8"))
        else:
            raise TypeError(
                f"CanonicalJSONProvider expected path, JSON string, or dict; got {type(source).__name__}."
            )

        if "draw" in raw and "draws" not in raw:
            return CanonicalDrawImport.model_validate(raw).to_edition_import()
        return CanonicalEditionImport.model_validate(raw)
