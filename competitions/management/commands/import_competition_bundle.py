import json
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from pydantic import ValidationError

from competitions.importers.pipeline import run_import
from competitions.importers.providers import CanonicalJSONProvider
from competitions.models import HandicapRuleSet
from competitions.services.identities import (
    IdentitiesManifestIn,
    apply_identities_manifest,
)


class Command(BaseCommand):
    help = (
        "Import a directory of canonical edition JSON bundles chronologically "
        "(optionally applying identities.json first)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dir",
            dest="bundle_dir",
            required=True,
            help="Directory containing edition *.json files.",
        )
        parser.add_argument(
            "--identities",
            dest="identities_path",
            default="",
            help="Optional path to identities.json (defaults to <dir>/identities.json if present).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Run identities + full chronological bundle import inside a rolled-back transaction.",
        )
        parser.add_argument(
            "--draft",
            action="store_true",
            default=False,
            help="Force is_public=False on imported editions for staff review before publishing.",
        )
        parser.add_argument(
            "--unresolved-out",
            dest="unresolved_out",
            default="",
            help="Optional JSON output path listing deduplicated unresolved identities + suggestions.",
        )

    def handle(self, *args, **options):
        bundle_dir = Path(options["bundle_dir"])
        if not bundle_dir.is_dir():
            raise CommandError(f"Bundle directory not found: {bundle_dir}")

        identities_arg = (options.get("identities_path") or "").strip()
        identities_file = (
            Path(identities_arg)
            if identities_arg
            else bundle_dir / "identities.json"
        )
        if identities_arg and not identities_file.exists():
            raise CommandError(f"Identities file not found: {identities_file}")

        unresolved_out_arg = (options.get("unresolved_out") or "").strip()
        unresolved_out_path = (
            Path(unresolved_out_arg).resolve() if unresolved_out_arg else None
        )

        provider = CanonicalJSONProvider()
        loaded_bundles: list[tuple[Path, object]] = []
        for path in sorted(bundle_dir.glob("*.json")):
            if path.resolve() == identities_file.resolve():
                continue
            if unresolved_out_path and path.resolve() == unresolved_out_path:
                continue
            if "unresolved" in path.name.lower():
                continue
            try:
                canonical = provider.load(path)
            except (ValidationError, ValueError, TypeError) as exc:
                raise CommandError(f"Invalid bundle JSON {path}: {exc}") from exc
            loaded_bundles.append((path, canonical))

        if not loaded_bundles:
            raise CommandError(f"No edition JSON bundles found in {bundle_dir}")

        loaded_bundles.sort(
            key=lambda item: (item[1].edition.year, item[1].competition.slug, item[0].name)
        )

        if HandicapRuleSet.objects.filter(year=2026).count() == 0:
            call_command("seed_brookside_rulesets", stdout=self.stdout)

        dry_run = bool(options["dry_run"])
        force_draft = bool(options["draft"])

        aggregated_unresolved: dict[str, dict] = {}
        total_warnings = 0

        with transaction.atomic():
            if identities_file.exists():
                try:
                    manifest = IdentitiesManifestIn.model_validate_json(
                        identities_file.read_text(encoding="utf-8")
                    )
                except (ValidationError, ValueError) as exc:
                    raise CommandError(
                        f"Invalid identities JSON in {identities_file}: {exc}"
                    ) from exc

                # Run with dry_run=False inside outer bundle atomic block so later
                # editions in the bundle dry-run see the resolved identities too.
                id_res = apply_identities_manifest(manifest, dry_run=False)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Identities ({identities_file.name}): {json.dumps(id_res['stats'], sort_keys=True)}"
                    )
                )
                for w in id_res["warnings"]:
                    self.stdout.write(self.style.WARNING(f"  [identity] {w}"))

            for path, canonical in loaded_bundles:
                res = run_import(
                    canonical,
                    provider_name=provider.name,
                    source_ref=str(path),
                    dry_run=False,
                    force_draft=force_draft,
                )
                ed_label = f"{canonical.competition.slug} {canonical.edition.year}"
                self.stdout.write(
                    f"  {ed_label} ({path.name}): "
                    f"draws={len(canonical.draws)}, "
                    f"matches_created={res.stats.get('matches_created', 0)}, "
                    f"matches_updated={res.stats.get('matches_updated', 0)}, "
                    f"ratings={res.stats.get('ratings_upserted', 0)}, "
                    f"grades_hydrated={res.stats.get('grades_hydrated', 0)}, "
                    f"warnings={len(res.warnings)}, "
                    f"unresolved={len(res.unresolved_identities)}"
                )
                total_warnings += len(res.warnings)
                for w in res.warnings[:10]:
                    self.stdout.write(self.style.WARNING(f"    - {w}"))
                if len(res.warnings) > 10:
                    self.stdout.write(
                        self.style.WARNING(
                            f"    ... +{len(res.warnings) - 10} more warning(s)"
                        )
                    )

                for item in res.unresolved_identities:
                    norm = item["normalized_name"]
                    entry = aggregated_unresolved.get(norm)
                    if entry is None:
                        aggregated_unresolved[norm] = {
                            "raw_name": item["raw_name"],
                            "normalized_name": norm,
                            "seen_in": [ed_label],
                            "suggested_candidates": item.get("suggested_candidates", []),
                        }
                    elif ed_label not in entry["seen_in"]:
                        entry["seen_in"].append(ed_label)

            if dry_run:
                transaction.set_rollback(True)

        if unresolved_out_path is not None:
            unresolved_list = sorted(
                aggregated_unresolved.values(),
                key=lambda x: x["normalized_name"],
            )
            unresolved_out_path.parent.mkdir(parents=True, exist_ok=True)
            unresolved_out_path.write_text(
                json.dumps(unresolved_list, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            self.stdout.write(
                f"Wrote {len(unresolved_list)} deduplicated unresolved identities to {unresolved_out_path}"
            )

        mode_label = "DRY-RUN (rolled back)" if dry_run else "COMMITTED"
        self.stdout.write(
            self.style.SUCCESS(
                f"Bundle import [{mode_label}] complete: "
                f"editions={len(loaded_bundles)}, "
                f"unique_unresolved={len(aggregated_unresolved)}, "
                f"warnings={total_warnings}"
            )
        )
