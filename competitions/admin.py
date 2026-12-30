import json

from django import forms
from django.contrib import admin, messages
from django.shortcuts import render
from django.utils.html import format_html

from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    CompetitorAlias,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
    ImportRun,
    Round,
    TournamentMatch,
    UnresolvedIdentity,
)
from competitions.services.identity_admin import (
    anonymize_competitors,
    link_competitor_to_ladder_player,
    resolve_unresolved_create_new,
    resolve_unresolved_to_existing,
)
from competitions.services.notifications import (
    capture_match_notification_context,
    notify_draws_published,
    notify_tournament_match_decided,
)
from ladder.models import Player as LadderPlayer


class LinkUnresolvedForm(forms.Form):
    competitor = forms.ModelChoiceField(
        queryset=Competitor.objects.order_by("last_name", "first_name"),
        required=True,
        label="Target Competitor",
    )


class LinkLadderPlayerForm(forms.Form):
    ladder_player = forms.ModelChoiceField(
        queryset=LadderPlayer.objects.filter(competitor__isnull=True).order_by(
            "last_name", "first_name"
        ),
        required=True,
        label="Target Ladder Player",
    )


@admin.register(Competition)
class CompetitionAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "competition_type", "accent_color", "updated_at")
    list_filter = ("competition_type",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(HandicapRuleSet)
class HandicapRuleSetAdmin(admin.ModelAdmin):
    list_display = ("name", "year", "table_counts", "updated_at")
    list_filter = ("year",)
    search_fields = ("name", "notes")

    @admin.display(description="Tables (T1 / T2 / T3)")
    def table_counts(self, obj: HandicapRuleSet) -> str:
        t1 = len(obj.men_mixed_table_json or {})
        t2 = len(obj.women_table_json or {})
        t3 = len(obj.doubles_combined_table_json or {})
        return f"{t1} / {t2} / {t3}"


@admin.register(CompetitionEdition)
class CompetitionEditionAdmin(admin.ModelAdmin):
    list_display = (
        "competition",
        "year",
        "name",
        "status",
        "is_public",
        "handicap_ruleset",
        "end_date",
    )
    list_filter = ("competition", "status", "is_public", "year")
    search_fields = ("name", "slug", "competition__name", "notes")
    raw_id_fields = ("handicap_ruleset",)

    def save_model(self, request, obj, form, change):
        was_public = False
        prev_status = None
        if change and obj.pk:
            prev = (
                CompetitionEdition.objects.filter(pk=obj.pk)
                .values("is_public", "status")
                .first()
            )
            if prev:
                was_public = bool(prev["is_public"])
                prev_status = prev["status"]
        super().save_model(request, obj, form, change)
        if obj.is_public and (not was_public or prev_status != obj.status):
            notify_draws_published(obj)


class CompetitorAliasInline(admin.TabularInline):
    model = CompetitorAlias
    extra = 0
    fields = ("raw_name", "normalized_name", "source", "external_id")
    readonly_fields = ("normalized_name",)


@admin.register(Competitor)
class CompetitorAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "first_name",
        "last_name",
        "gender",
        "club_team_tier",
        "ladder_player",
        "user",
        "is_anonymized",
        "anonymized_label",
    )
    list_filter = ("is_anonymized", "gender", "club_team_tier")
    search_fields = ("first_name", "last_name", "aliases__raw_name", "aliases__normalized_name")
    raw_id_fields = ("ladder_player", "user")
    readonly_fields = ("merge_history",)
    inlines = [CompetitorAliasInline]
    actions = ["link_to_ladder_player", "anonymize_selected_competitors"]

    @admin.action(description="Anonymize selected competitors (set is_anonymized=True)")
    def anonymize_selected_competitors(self, request, queryset):
        updated = anonymize_competitors(queryset)
        self.message_user(
            request,
            f"Anonymized {updated} competitor(s).",
            level=messages.SUCCESS,
        )

    @admin.action(description="Link selected competitor to a ladder.Player")
    def link_to_ladder_player(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(
                request,
                "Select exactly one Competitor to link to a ladder.Player.",
                level=messages.WARNING,
            )
            return None

        competitor = queryset.first()
        if request.POST.get("apply"):
            form = LinkLadderPlayerForm(request.POST)
            if form.is_valid():
                lp = form.cleaned_data["ladder_player"]
                link_competitor_to_ladder_player(competitor, lp)
                self.message_user(
                    request,
                    f"Linked {competitor} to ladder player {lp.full_name(authenticated=True)}.",
                    level=messages.SUCCESS,
                )
                return None
        else:
            form = LinkLadderPlayerForm()

        return render(
            request,
            "admin/competitions/link_ladder_player.html",
            {
                **self.admin_site.each_context(request),
                "competitor": competitor,
                "form": form,
                "title": "Link Competitor to Ladder Player",
            },
        )


@admin.register(CompetitorAlias)
class CompetitorAliasAdmin(admin.ModelAdmin):
    list_display = ("raw_name", "normalized_name", "competitor", "source", "external_id")
    list_filter = ("source",)
    search_fields = ("raw_name", "normalized_name", "external_id", "competitor__first_name", "competitor__last_name")
    raw_id_fields = ("competitor",)


@admin.register(ImportRun)
class ImportRunAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "provider",
        "edition",
        "dry_run",
        "status",
        "warnings_count",
        "created_at",
    )
    list_filter = ("provider", "status", "dry_run")
    search_fields = ("source_ref", "payload_hash")
    readonly_fields = (
        "provider",
        "source_ref",
        "edition",
        "dry_run",
        "status",
        "payload_hash",
        "formatted_stats",
        "formatted_warnings",
        "raw_payload_json",
        "created_at",
    )
    exclude = ("stats_json", "warnings_json")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Warnings")
    def warnings_count(self, obj: ImportRun) -> int:
        return len(obj.warnings_json or [])

    @admin.display(description="Warnings")
    def formatted_warnings(self, obj: ImportRun):
        warnings = obj.warnings_json or []
        if not warnings:
            return "None"
        return format_html(
            "<pre style='white-space: pre-wrap'>{}</pre>",
            "\n".join(f"- {w}" for w in warnings),
        )

    @admin.display(description="Stats")
    def formatted_stats(self, obj: ImportRun):
        return format_html(
            "<pre style='white-space: pre-wrap'>{}</pre>",
            json.dumps(obj.stats_json or {}, indent=2, sort_keys=True),
        )


@admin.register(UnresolvedIdentity)
class UnresolvedIdentityAdmin(admin.ModelAdmin):
    list_display = (
        "raw_name",
        "normalized_name",
        "status",
        "top_suggestion",
        "resolved_competitor",
        "import_run",
        "created_at",
    )
    list_filter = ("status", "import_run__provider")
    search_fields = ("raw_name", "normalized_name")
    raw_id_fields = ("import_run", "resolved_competitor")
    readonly_fields = ("formatted_suggestions", "created_at", "updated_at")
    actions = [
        "link_to_existing_competitor",
        "create_new_competitor",
        "mark_as_ignored",
    ]

    @admin.display(description="Top suggestion")
    def top_suggestion(self, obj: UnresolvedIdentity) -> str:
        cands = obj.suggested_candidates_json or []
        if not cands:
            return "—"
        top = cands[0]
        return f"{top.get('name', '?')} ({top.get('score', '?')})"

    @admin.display(description="Suggested candidates")
    def formatted_suggestions(self, obj: UnresolvedIdentity):
        return format_html(
            "<pre style='white-space: pre-wrap'>{}</pre>",
            json.dumps(obj.suggested_candidates_json or [], indent=2),
        )

    @admin.action(description="Link selected unresolved identity to existing Competitor")
    def link_to_existing_competitor(self, request, queryset):
        items = list(queryset.select_related("import_run"))
        if request.POST.get("apply"):
            form = LinkUnresolvedForm(request.POST)
            if form.is_valid():
                target = form.cleaned_data["competitor"]
                total_backfilled = 0
                for item in items:
                    res = resolve_unresolved_to_existing(item, target)
                    total_backfilled += res["backfilled_members"]
                self.message_user(
                    request,
                    f"Linked {len(items)} unresolved identit(ies) to {target} "
                    f"(backfilled {total_backfilled} entrant member(s)).",
                    level=messages.SUCCESS,
                )
                return None
        else:
            initial = {}
            if len(items) == 1 and items[0].suggested_candidates_json:
                first_cand = items[0].suggested_candidates_json[0]
                if first_cand.get("competitor_id"):
                    initial["competitor"] = first_cand["competitor_id"]
            form = LinkUnresolvedForm(initial=initial)

        return render(
            request,
            "admin/competitions/link_unresolved_identity.html",
            {
                **self.admin_site.each_context(request),
                "items": items,
                "form": form,
                "title": "Link Unresolved Identities to Competitor",
            },
        )

    @admin.action(description="Create new Competitor from selected unresolved identities")
    def create_new_competitor(self, request, queryset):
        created = 0
        total_backfilled = 0
        for item in queryset.select_related("import_run"):
            if item.status == UnresolvedIdentity.Status.PENDING:
                res = resolve_unresolved_create_new(item)
                created += 1
                total_backfilled += res["backfilled_members"]
        self.message_user(
            request,
            f"Created {created} new competitor(s) and backfilled {total_backfilled} entrant member(s).",
            level=messages.SUCCESS,
        )

    @admin.action(description="Mark selected unresolved identities as ignored")
    def mark_as_ignored(self, request, queryset):
        updated = queryset.update(status=UnresolvedIdentity.Status.IGNORED)
        self.message_user(
            request,
            f"Marked {updated} unresolved identit(ies) as ignored.",
            level=messages.INFO,
        )


@admin.register(EditionRating)
class EditionRatingAdmin(admin.ModelAdmin):
    list_display = (
        "edition",
        "category",
        "grade",
        "suggested_grade",
        "competitor",
        "competitor_a",
        "competitor_b",
        "overridden_by",
        "overridden_at",
    )
    list_filter = ("edition", "category", "grade")
    search_fields = (
        "competitor__first_name",
        "competitor__last_name",
        "competitor_a__first_name",
        "competitor_a__last_name",
        "competitor_b__first_name",
        "competitor_b__last_name",
        "override_reason",
    )
    raw_id_fields = ("competitor", "competitor_a", "competitor_b", "overridden_by")


@admin.register(Draw)
class DrawAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "edition",
        "gender_category",
        "is_doubles",
        "draw_format",
        "draw_size",
        "is_plate",
        "parent_draw",
    )
    list_filter = ("edition", "gender_category", "is_doubles", "is_plate")
    search_fields = ("name", "slug")
    raw_id_fields = ("parent_draw", "champion_entrant", "runner_up_entrant")


class DrawEntrantMemberInline(admin.TabularInline):
    model = DrawEntrantMember
    extra = 0
    fields = ("slot", "competitor", "raw_name")
    raw_id_fields = ("competitor",)


@admin.register(DrawEntrant)
class DrawEntrantAdmin(admin.ModelAdmin):
    list_display = ("id", "draw", "raw_label", "seed", "effective_grade", "is_bye", "pair_key")
    list_filter = ("draw__edition", "draw", "is_bye")
    search_fields = ("raw_label", "source_key", "pair_key")
    raw_id_fields = ("draw",)
    inlines = [DrawEntrantMemberInline]


@admin.register(DrawEntrantMember)
class DrawEntrantMemberAdmin(admin.ModelAdmin):
    list_display = ("entrant", "slot", "competitor", "raw_name")
    search_fields = ("raw_name", "competitor__first_name", "competitor__last_name")
    raw_id_fields = ("entrant", "competitor")


@admin.register(Round)
class RoundAdmin(admin.ModelAdmin):
    list_display = ("draw", "round_number", "name", "deadline_date")
    list_filter = ("draw__edition", "draw")
    ordering = ("draw", "round_number")


@admin.register(TournamentMatch)
class TournamentMatchAdmin(admin.ModelAdmin):
    list_display = (
        "draw",
        "round",
        "position_in_round",
        "entrant_a",
        "entrant_b",
        "winner",
        "outcome_type",
        "raw_score",
        "scheduled_court",
        "scheduled_start_time",
    )
    list_filter = ("draw__edition", "draw", "outcome_type")
    search_fields = ("source_key", "raw_score", "entrant_a__raw_label", "entrant_b__raw_label")
    raw_id_fields = (
        "draw",
        "round",
        "entrant_a",
        "entrant_b",
        "winner",
        "source_match_a",
        "source_match_b",
    )

    def save_model(self, request, obj, form, change):
        prev_winner_id = None
        pending_plate_ids: set[int] = set()
        if change and obj.pk:
            existing = TournamentMatch.objects.filter(pk=obj.pk).first()
            if existing is not None:
                ctx = capture_match_notification_context(existing)
                prev_winner_id = ctx["prev_winner_id"]
                pending_plate_ids = ctx["pending_plate_entrant_ids"]
        super().save_model(request, obj, form, change)
        notify_tournament_match_decided(
            obj,
            prev_winner_id=prev_winner_id,
            actor_user_id=getattr(request.user, "id", None),
            pending_plate_entrant_ids=pending_plate_ids,
        )
