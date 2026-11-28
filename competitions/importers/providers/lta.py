from pathlib import Path
from typing import Any

from competitions.importers.providers.base import BaseDrawProvider, register_provider
from competitions.importers.schemas import CanonicalEditionImport


@register_provider
class LTATournamentSoftwareProvider(BaseDrawProvider):
    """
    Phase 2+ placeholder provider for LTA / TournamentSoftware draws.

    Design notes for future implementation:
    - TournamentSoftware / LTA Competition pages sit behind cookie consent walls
      and JavaScript-rendered draw tables; avoid brittle live HTTP scraping.
    - Accept saved local HTML snapshots (e.g., downloaded draw pages or Print View
      HTML) and extract LTA player external IDs into `CanonicalEntrantInput.external_ids`
      so `CompetitorAlias.external_id` resolves players deterministically across years.
    """

    name = "lta"

    def load(
        self,
        source: str | Path | dict | list[list[Any]],
        **kwargs,
    ) -> CanonicalEditionImport:
        raise NotImplementedError(
            "LTATournamentSoftwareProvider is scaffolded for a future phase "
            "(saved HTML snapshot ingestion). Use 'json' or 'gsheets' in Phase 1."
        )
