import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { apiClient, extractApiError } from "../../api/client";
import type {
  OrganiserCompetitorOut,
  OrganiserCompetitorTeamItemOut,
  OrganiserEntrantQueueItemOut,
  OrganiserPeopleSearchOptionOut,
  OrganiserRatingRowOut,
} from "../../api/types";
import { BROOKSIDE_THEME } from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Button, Card, EmptyState } from "../ui";

const DEFAULT_GRADE_SCALE = [
  "A*",
  "A",
  "B",
  "C",
  "D",
  "E",
  "F",
  "G",
  "H",
  "J",
  "K",
  "L",
  "M",
];

type SheetCategory = "men" | "women" | "mixed";
type SortCol = "player" | "team" | "ladder" | "prior" | "rec" | "final";

function gradeRank(grade: string, scale: string[]): number {
  const idx = scale.indexOf(grade);
  return idx >= 0 ? idx : 99;
}

function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const m = /^(\d{4}-\d{2}-\d{2})/.exec(iso);
  return m ? m[1] : iso;
}

function buildLadderTooltip(row: OrganiserRatingRowOut): string {
  const s = row.signals;
  if (!s.ladder_division) {
    return "No active Singles Ladder division recorded for this period.";
  }
  const parts = [
    s.ladder_season_name ? `${s.ladder_season_name}: Div ${s.ladder_division}` : `Ladder Div ${s.ladder_division}`,
    `${s.ladder_matches_recent} recent match(es)` +
      (s.ladder_win_rate !== null && s.ladder_win_rate !== undefined
        ? ` (${s.ladder_win_rate.toFixed(0)}% wins)`
        : ""),
  ];
  if (
    s.ladder_div_delta !== null &&
    s.ladder_div_delta !== undefined &&
    s.ladder_div_delta !== 0
  ) {
    parts.push(
      s.ladder_div_delta < 0
        ? `Moved up ${-s.ladder_div_delta} division(s) vs prior year`
        : `Dropped ${s.ladder_div_delta} division(s) vs prior year`
    );
  }
  return parts.join("\n");
}

function buildPriorTooltip(row: OrganiserRatingRowOut): string {
  const s = row.signals;
  const parts: string[] = [];
  if (s.prior_brookside_grade) {
    parts.push(
      `Prior Brookside grade: ${s.prior_brookside_grade}` +
        (s.prior_brookside_year ? ` (${s.prior_brookside_year})` : "")
    );
  } else {
    parts.push("No prior Brookside rating on record.");
  }
  if (s.prior_brookside_finish) {
    parts.push(`Brookside finish: ${s.prior_brookside_finish}`);
  }
  if (s.prior_champs_finish) {
    parts.push(`Club Champs finish: ${s.prior_champs_finish}`);
  }
  return parts.join("\n");
}

function buildRecTooltip(
  row: OrganiserRatingRowOut,
  currentFinal: string
): string {
  const confLabel =
    row.confidence === "high"
      ? "High confidence"
      : row.confidence === "medium"
      ? "Medium confidence"
      : "Low confidence / New player";
  const parts = [row.formula_summary, confLabel];
  for (const h of row.adjustment_hints) {
    parts.push(`• ${h}`);
  }
  if (row.suggested_grade && row.suggested_grade !== "TBC" && currentFinal !== row.suggested_grade) {
    parts.push(`\nClick pill to set Final = ${row.suggested_grade}`);
  }
  return parts.join("\n");
}

function recStyle(conf: string, isTbc: boolean) {
  if (isTbc) {
    return { bg: "#F1F5F9", text: "#64748B", border: "#CBD5E1" };
  }
  if (conf === "high") {
    return { bg: "#DCFCE7", text: "#166534", border: "#86EFAC" };
  }
  if (conf === "medium") {
    return { bg: "#FEF3C7", text: "#92400E", border: "#FCD34D" };
  }
  return { bg: "#FEE2E2", text: "#991B1B", border: "#FCA5A5" };
}

export function RatingsReviewTable({
  year,
  rows,
  missingTeamCompetitors,
  tbcEntrants,
  gradeScale,
  initialCategory,
  onWorkspaceChanged,
  onOpenImport,
  onOpenDraw,
}: {
  year: number;
  rows: OrganiserRatingRowOut[];
  missingTeamCompetitors: OrganiserCompetitorTeamItemOut[];
  tbcEntrants: OrganiserEntrantQueueItemOut[];
  gradeScale?: string[];
  initialCategory?: SheetCategory;
  onWorkspaceChanged: () => void;
  onOpenImport: () => void;
  onOpenDraw: () => void;
}) {
  const scale = gradeScale && gradeScale.length > 0 ? gradeScale : DEFAULT_GRADE_SCALE;
  const gradeOptions = useMemo(() => ["TBC", ...scale], [scale]);

  const [activeSheet, setActiveSheet] = useState<SheetCategory>(
    initialCategory ?? "men"
  );
  useEffect(() => {
    if (initialCategory) {
      setActiveSheet(initialCategory);
    }
  }, [initialCategory]);

  const [search, setSearch] = useState("");
  const [filterTbc, setFilterTbc] = useState(false);
  const [filterLowNew, setFilterLowNew] = useState(false);
  const [filterNoTeam, setFilterNoTeam] = useState(false);
  const [filterWomanA, setFilterWomanA] = useState(false);
  const [sortCol, setSortCol] = useState<SortCol>("final");
  const [sortAsc, setSortAsc] = useState(true);

  const [optGrades, setOptGrades] = useState<Record<string, string>>({});
  const [optTeams, setOptTeams] = useState<Record<number, number | null>>({});
  const [optGenders, setOptGenders] = useState<Record<number, string>>({});
  const [draftNotes, setDraftNotes] = useState<Record<string, string>>({});

  const [saveState, setSaveState] = useState<
    { kind: "saving" | "ok" | "err"; text: string } | null
  >(null);
  const clearTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Collapsible historical TBC placeholder slot linking (only shown if placeholders exist)
  const [showPlaceholders, setShowPlaceholders] = useState(false);
  const [linkTarget, setLinkTarget] = useState<{
    entrant: OrganiserEntrantQueueItemOut;
    slot: number;
  } | null>(null);
  const [linkQuery, setLinkQuery] = useState("");
  const [newFirst, setNewFirst] = useState("");
  const [newLast, setNewLast] = useState("");
  const [newGender, setNewGender] = useState("");

  useEffect(() => {
    setOptGrades({});
    setOptTeams({});
    setOptGenders({});
    setDraftNotes({});
  }, [year]);

  useEffect(() => {
    return () => {
      if (clearTimerRef.current) clearTimeout(clearTimerRef.current);
    };
  }, []);

  const flashSaved = (text: string) => {
    if (clearTimerRef.current) clearTimeout(clearTimerRef.current);
    setSaveState({ kind: "ok", text });
    clearTimerRef.current = setTimeout(() => {
      setSaveState(null);
    }, 2400);
  };

  const sheetCounts = useMemo(() => {
    const out = {
      men: { total: 0, tbc: 0 },
      women: { total: 0, tbc: 0 },
      mixed: { total: 0, tbc: 0 },
    };
    for (const r of rows) {
      const cat = r.category as SheetCategory;
      if (!out[cat]) continue;
      out[cat].total += 1;
      const eff = optGrades[r.row_key] ?? r.final_grade;
      if (eff === "TBC") out[cat].tbc += 1;
    }
    return out;
  }, [rows, optGrades]);

  // Build individual rating lookup for displaying Man / Woman grades in Mixed sheet
  const indivByCompId = useMemo(() => {
    const map = new Map<number, { grade: string; suggested: string }>();
    for (const r of rows) {
      if ((r.category === "men" || r.category === "women") && r.competitor?.id) {
        const g = optGrades[r.row_key] ?? r.final_grade;
        map.set(r.competitor.id, {
          grade: g !== "TBC" ? g : r.suggested_grade || "TBC",
          suggested: r.suggested_grade,
        });
      }
    }
    return map;
  }, [rows, optGrades]);

  const sheetRows = useMemo(
    () => rows.filter((r) => r.category === activeSheet),
    [rows, activeSheet]
  );

  const fillableCount = useMemo(
    () =>
      sheetRows.filter((r) => {
        const cur = optGrades[r.row_key] ?? r.final_grade;
        return cur === "TBC" && r.suggested_grade && r.suggested_grade !== "TBC";
      }).length,
    [sheetRows, optGrades]
  );

  const filteredSortedRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = sheetRows.filter((r) => {
      const curFinal = optGrades[r.row_key] ?? r.final_grade;
      const curTeam =
        r.competitor && r.competitor.id in optTeams
          ? optTeams[r.competitor.id]
          : r.competitor?.club_team_tier ?? null;

      if (filterTbc && curFinal !== "TBC") return false;
      if (filterLowNew && r.confidence !== "low" && !r.is_new_player) return false;
      if (activeSheet !== "mixed" && filterNoTeam && curTeam !== null) return false;
      if (activeSheet === "mixed" && filterWomanA && !r.woman_a_override_indicator) {
        return false;
      }
      if (!q) return true;
      const divStr = r.signals.ladder_division ? `div ${r.signals.ladder_division}` : "";
      return (
        r.display_label.toLowerCase().includes(q) ||
        curFinal.toLowerCase() === q ||
        r.suggested_grade.toLowerCase() === q ||
        (r.override_reason || "").toLowerCase().includes(q) ||
        divStr.includes(q)
      );
    });

    const dir = sortAsc ? 1 : -1;
    return [...list].sort((a, b) => {
      const aFinal = optGrades[a.row_key] ?? a.final_grade;
      const bFinal = optGrades[b.row_key] ?? b.final_grade;
      if (sortCol === "player") {
        return dir * a.display_label.localeCompare(b.display_label);
      }
      if (sortCol === "team") {
        const at =
          a.competitor && a.competitor.id in optTeams
            ? optTeams[a.competitor.id]
            : a.competitor?.club_team_tier ?? null;
        const bt =
          b.competitor && b.competitor.id in optTeams
            ? optTeams[b.competitor.id]
            : b.competitor?.club_team_tier ?? null;
        const av = at === null ? 99 : at === 0 ? 50 : at;
        const bv = bt === null ? 99 : bt === 0 ? 50 : bt;
        if (av !== bv) return dir * (av - bv);
      } else if (sortCol === "ladder") {
        const av = a.signals.ladder_division ?? 999;
        const bv = b.signals.ladder_division ?? 999;
        if (av !== bv) return dir * (av - bv);
      } else if (sortCol === "prior") {
        const av = gradeRank(a.signals.prior_brookside_grade || "TBC", scale);
        const bv = gradeRank(b.signals.prior_brookside_grade || "TBC", scale);
        if (av !== bv) return dir * (av - bv);
      } else if (sortCol === "rec") {
        const av = gradeRank(a.suggested_grade || "TBC", scale);
        const bv = gradeRank(b.suggested_grade || "TBC", scale);
        if (av !== bv) return dir * (av - bv);
      } else {
        const av = gradeRank(aFinal, scale);
        const bv = gradeRank(bFinal, scale);
        if (av !== bv) return dir * (av - bv);
        const ar = gradeRank(a.suggested_grade || "TBC", scale);
        const br = gradeRank(b.suggested_grade || "TBC", scale);
        if (ar !== br) return dir * (ar - br);
      }
      return a.display_label.localeCompare(b.display_label);
    });
  }, [
    sheetRows,
    search,
    filterTbc,
    filterLowNew,
    filterNoTeam,
    filterWomanA,
    activeSheet,
    sortCol,
    sortAsc,
    optGrades,
    optTeams,
    scale,
  ]);

  const unresolvedGenderItems = useMemo(
    () =>
      missingTeamCompetitors.filter((item) => {
        const g =
          item.competitor.id in optGenders
            ? optGenders[item.competitor.id]
            : item.competitor.gender;
        return !g;
      }),
    [missingTeamCompetitors, optGenders]
  );

  const placeholderEntrants = useMemo(
    () =>
      tbcEntrants.filter((e) =>
        e.issue_reasons.some(
          (r) =>
            r === "tbc_placeholder_member" ||
            r === "unlinked_member" ||
            r === "no_members"
        )
      ),
    [tbcEntrants]
  );

  const saveRatingMutation = useMutation({
    mutationFn: async ({
      row,
      grade,
      overrideReason,
    }: {
      row: OrganiserRatingRowOut;
      grade: string;
      overrideReason: string;
    }) => {
      setSaveState({ kind: "saving", text: "Saving…" });
      const { data, error } = await apiClient.PUT(
        "/v1/competitions/organiser/brookside/{year}/ratings/",
        {
          params: { path: { year } },
          body: {
            category: row.category,
            competitor_id:
              row.category === "mixed" ? null : row.competitor?.id ?? null,
            competitor_a_id:
              row.category === "mixed" ? row.competitor_a?.id ?? null : null,
            competitor_b_id:
              row.category === "mixed" ? row.competitor_b?.id ?? null : null,
            grade,
            suggested_grade: row.suggested_grade,
            override_reason: overrideReason,
            notes: row.notes || "",
            sync_draw_entrants: true,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not save rating."));
      }
      return data;
    },
    onSuccess: (res, vars) => {
      flashSaved(`Saved ${vars.row.display_label}: ${res.final_grade}`);
      onWorkspaceChanged();
    },
    onError: (err: Error, vars) => {
      setOptGrades((prev) => {
        const next = { ...prev };
        delete next[vars.row.row_key];
        return next;
      });
      setSaveState({ kind: "err", text: err.message });
    },
  });

  const bulkFillRecMutation = useMutation({
    mutationFn: async () => {
      setSaveState({ kind: "saving", text: `Filling ${activeSheet} TBC…` });
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/brookside/{year}/ratings/apply-suggestions/",
        {
          params: { path: { year } },
          body: {
            confidence_levels: ["high", "medium", "low"],
            overwrite_existing: false,
            categories: [activeSheet],
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not fill recommendations."));
      }
      return data;
    },
    onSuccess: (res) => {
      setOptGrades({});
      flashSaved(`Filled ${res.applied_count} TBC rating(s) from Rec`);
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setSaveState({ kind: "err", text: err.message });
    },
  });

  const updateCompetitorMetaMutation = useMutation({
    mutationFn: async ({
      competitorId,
      teamTier,
      clearTeam,
      gender,
    }: {
      competitorId: number;
      teamTier?: number | null;
      clearTeam?: boolean;
      gender?: string;
    }) => {
      setSaveState({ kind: "saving", text: "Saving…" });
      const body: Record<string, unknown> = {};
      if (clearTeam) {
        body.clear_club_team_tier = true;
      } else if (teamTier !== undefined) {
        body.club_team_tier = teamTier;
      }
      if (gender !== undefined) {
        body.gender = gender;
      }
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/competitors/{competitor_id}/",
        {
          params: { path: { competitor_id: competitorId } },
          body: body as never,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update player."));
      }
      return data;
    },
    onSuccess: (res) => {
      flashSaved(`Updated ${res.display_name}`);
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setSaveState({ kind: "err", text: err.message });
    },
  });

  const linkSearchQuery = useQuery({
    queryKey: ["organiser-placeholder-search", linkQuery.trim()],
    enabled: Boolean(linkTarget && linkQuery.trim().length >= 2),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/people/search/",
        { params: { query: { q: linkQuery.trim(), limit: 15 } } }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Search failed."));
      }
      return data.options;
    },
  });

  const linkEntrantMutation = useMutation({
    mutationFn: async ({
      entrant,
      slot,
      choice,
    }: {
      entrant: OrganiserEntrantQueueItemOut;
      slot: number;
      choice: {
        competitor_id?: number | null;
        ladder_player_id?: number | null;
        raw_name?: string;
      };
    }) => {
      setSaveState({ kind: "saving", text: "Linking slot…" });
      const merged = entrant.members
        .filter((m) => m.slot !== slot)
        .map((m) => ({
          slot: m.slot,
          competitor_id: m.competitor_id,
          raw_name: m.raw_name,
        }));
      merged.push({
        slot,
        competitor_id: choice.competitor_id ?? null,
        ...(choice.ladder_player_id
          ? { ladder_player_id: choice.ladder_player_id }
          : {}),
        raw_name: choice.raw_name ?? "",
      });
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/entrants/{entrant_id}/",
        {
          params: { path: { entrant_id: entrant.entrant_id } },
          body: { members: merged, also_save_edition_rating: true } as never,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not link player."));
      }
      return data;
    },
    onSuccess: (res) => {
      setLinkTarget(null);
      setLinkQuery("");
      setNewFirst("");
      setNewLast("");
      setNewGender("");
      flashSaved(`Linked ${res.display_label}`);
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setSaveState({ kind: "err", text: err.message });
    },
  });

  const handleSortClick = (col: SortCol) => {
    if (sortCol === col) {
      setSortAsc((prev) => !prev);
    } else {
      setSortCol(col);
      setSortAsc(true);
    }
  };

  const sortArrow = (col: SortCol) =>
    sortCol === col ? (sortAsc ? " ▲" : " ▼") : "";

  const handleSetGrade = (row: OrganiserRatingRowOut, nextGrade: string) => {
    setOptGrades((prev) => ({ ...prev, [row.row_key]: nextGrade }));
    const reason = draftNotes[row.row_key] ?? row.override_reason ?? "";
    saveRatingMutation.mutate({ row, grade: nextGrade, overrideReason: reason });
  };

  const handleSetTeam = (compId: number, rawVal: string) => {
    const clearTeam = rawVal === "";
    const parsed = clearTeam ? null : Number(rawVal);
    setOptTeams((prev) => ({ ...prev, [compId]: parsed }));
    updateCompetitorMetaMutation.mutate({
      competitorId: compId,
      teamTier: parsed ?? undefined,
      clearTeam,
    });
  };

  const handleSetGender = (compId: number, g: string) => {
    setOptGenders((prev) => ({ ...prev, [compId]: g }));
    updateCompetitorMetaMutation.mutate({ competitorId: compId, gender: g });
  };

  const renderMixedPartnerLabel = (partner: OrganiserCompetitorOut | null | undefined) => {
    if (!partner) return "—";
    const info = indivByCompId.get(partner.id);
    const gStr = partner.id in optGenders ? optGenders[partner.id] : partner.gender;
    if (!info && !gStr) return partner.display_name;
    return `${partner.display_name}${info ? ` (${info.grade})` : ""}`;
  };

  const resolveMixedPair = (row: OrganiserRatingRowOut) => {
    const ca = row.competitor_a;
    const cb = row.competitor_b;
    const ga = ca ? (ca.id in optGenders ? optGenders[ca.id] : ca.gender) : "";
    const gb = cb ? (cb.id in optGenders ? optGenders[cb.id] : cb.gender) : "";
    let man: OrganiserCompetitorOut | null = null;
    let woman: OrganiserCompetitorOut | null = null;
    if (ga === "men" && gb === "women") {
      man = ca ?? null;
      woman = cb ?? null;
    } else if (ga === "women" && gb === "men") {
      man = cb ?? null;
      woman = ca ?? null;
    }
    return { man, woman, ga, gb };
  };

  const renderSelectBoxStyle = (
    curFinal: string,
    suggested: string
  ): React.CSSProperties => {
    const base: React.CSSProperties = {
      fontSize: 13,
      fontWeight: 800,
      padding: "4px 6px",
      borderRadius: 5,
      border: "1px solid #CBD5E1",
      cursor: "pointer",
      minWidth: 64,
    };
    if (curFinal === "TBC") {
      return {
        ...base,
        backgroundColor: "#FEF3C7",
        color: "#92400E",
        borderColor: "#F59E0B",
      };
    }
    if (suggested && suggested !== "TBC" && curFinal !== suggested) {
      return {
        ...base,
        backgroundColor: "#DBEAFE",
        color: "#1E3A8A",
        borderColor: "#60A5FA",
      };
    }
    return {
      ...base,
      backgroundColor: "#FFFFFF",
      color: "#0F172A",
    };
  };

  return (
    <View style={styles.container}>
      {/* Unresolved Gender Quick Strip (only shown if anyone lacks M/W) */}
      {unresolvedGenderItems.length > 0 ? (
        <View style={styles.genderBanner}>
          <Text style={styles.genderBannerLabel}>
            Unset gender ({unresolvedGenderItems.length}):
          </Text>
          <View style={styles.genderChipsWrap}>
            {unresolvedGenderItems.slice(0, 14).map((item) => (
              <View key={item.competitor.id} style={styles.genderChip}>
                <Text style={styles.genderChipName}>
                  {item.competitor.display_name}
                </Text>
                {(["men", "women"] as const).map((g) => (
                  <Pressable
                    key={g}
                    onPress={() => handleSetGender(item.competitor.id, g)}
                    style={styles.genderQuickBtn}
                  >
                    <Text style={styles.genderQuickBtnText}>
                      {g === "men" ? "M" : "W"}
                    </Text>
                  </Pressable>
                ))}
              </View>
            ))}
            {unresolvedGenderItems.length > 14 ? (
              <Text style={styles.genderMoreText}>
                +{unresolvedGenderItems.length - 14} more
              </Text>
            ) : null}
          </View>
        </View>
      ) : null}

      {/* Spreadsheet Chrome Card */}
      <Card style={styles.sheetCard}>
        {/* Worksheet Tabs + Search + Filter Chips + Save Indicator */}
        <View style={styles.sheetHeaderBar}>
          <View style={styles.sheetTabsRow}>
            {(
              [
                { id: "men", label: "Men" },
                { id: "women", label: "Women" },
                { id: "mixed", label: "Mixed" },
              ] as const
            ).map((tab) => {
              const active = activeSheet === tab.id;
              const info = sheetCounts[tab.id];
              return (
                <Pressable
                  key={tab.id}
                  onPress={() => setActiveSheet(tab.id)}
                  style={[
                    styles.sheetTab,
                    active && {
                      backgroundColor: BROOKSIDE_THEME.primary,
                      borderColor: BROOKSIDE_THEME.primary,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.sheetTabText,
                      active && styles.sheetTabTextActive,
                    ]}
                  >
                    {tab.label} ({info.total})
                  </Text>
                  {info.tbc > 0 ? (
                    <View
                      style={[
                        styles.tbcMiniPill,
                        active && styles.tbcMiniPillOnActive,
                      ]}
                    >
                      <Text
                        style={[
                          styles.tbcMiniPillText,
                          active && styles.tbcMiniPillTextOnActive,
                        ]}
                      >
                        {info.tbc} TBC
                      </Text>
                    </View>
                  ) : null}
                </Pressable>
              );
            })}
          </View>

          <View style={styles.sheetToolsRow}>
            <View style={styles.searchWrap}>
              <Ionicons name="search" size={14} color={colors.textMuted} />
              <TextInput
                value={search}
                onChangeText={setSearch}
                placeholder="Filter name, grade, div…"
                placeholderTextColor={colors.textMuted}
                autoCapitalize="none"
                autoCorrect={false}
                style={styles.searchInput}
              />
              {search ? (
                <Pressable onPress={() => setSearch("")} hitSlop={6}>
                  <Ionicons name="close-circle" size={14} color={colors.textMuted} />
                </Pressable>
              ) : null}
            </View>

            <Pressable
              onPress={() => setFilterTbc((v) => !v)}
              style={[styles.chipFilter, filterTbc && styles.chipFilterActive]}
            >
              <Text
                style={[
                  styles.chipFilterText,
                  filterTbc && styles.chipFilterTextActive,
                ]}
              >
                TBC
              </Text>
            </Pressable>

            <Pressable
              onPress={() => setFilterLowNew((v) => !v)}
              style={[styles.chipFilter, filterLowNew && styles.chipFilterActive]}
            >
              <Text
                style={[
                  styles.chipFilterText,
                  filterLowNew && styles.chipFilterTextActive,
                ]}
              >
                New/Low
              </Text>
            </Pressable>

            {activeSheet !== "mixed" ? (
              <Pressable
                onPress={() => setFilterNoTeam((v) => !v)}
                style={[styles.chipFilter, filterNoTeam && styles.chipFilterActive]}
              >
                <Text
                  style={[
                    styles.chipFilterText,
                    filterNoTeam && styles.chipFilterTextActive,
                  ]}
                >
                  Team ?
                </Text>
              </Pressable>
            ) : (
              <Pressable
                onPress={() => setFilterWomanA((v) => !v)}
                style={[styles.chipFilter, filterWomanA && styles.chipFilterActive]}
              >
                <Text
                  style={[
                    styles.chipFilterText,
                    filterWomanA && styles.chipFilterTextActive,
                  ]}
                >
                  Woman=A/A*
                </Text>
              </Pressable>
            )}

            <View style={styles.rightMetaGroup}>
              {saveState ? (
                <Text
                  style={[
                    styles.saveStatusText,
                    saveState.kind === "err"
                      ? { color: colors.danger }
                      : saveState.kind === "ok"
                      ? { color: colors.courtGreen }
                      : { color: colors.textMuted },
                  ]}
                  numberOfLines={1}
                >
                  {saveState.text}
                </Text>
              ) : null}

              {fillableCount > 0 ? (
                <Pressable
                  onPress={() => bulkFillRecMutation.mutate()}
                  disabled={bulkFillRecMutation.isPending}
                  style={styles.fillRecBtn}
                >
                  <Text style={styles.fillRecBtnText}>
                    Fill {fillableCount} TBC from Rec
                  </Text>
                </Pressable>
              ) : null}

              <Pressable onPress={onOpenImport} style={styles.addLinkBtn}>
                <Text style={styles.addLinkBtnText}>+ Import / Add</Text>
              </Pressable>
            </View>
          </View>
        </View>

        {/* Sheet Body */}
        {sheetRows.length === 0 ? (
          <View style={styles.emptySheetBox}>
            {activeSheet === "mixed" ? (
              <View style={styles.emptyInline}>
                <Text style={styles.emptyMsg}>
                  No Mixed pairs drawn yet for Brookside {year}. Pair Mixed
                  entrants first, then set pair grades here.
                </Text>
                <Button
                  label="Go to Draw & Pairs →"
                  size="sm"
                  onPress={onOpenDraw}
                />
              </View>
            ) : (
              <View style={styles.emptyInline}>
                <Text style={styles.emptyMsg}>
                  No {activeSheet === "men" ? "Men" : "Women"} entries yet for
                  Brookside {year}.
                </Text>
                <Button
                  label="Import ClubSolution CSV →"
                  size="sm"
                  onPress={onOpenImport}
                />
              </View>
            )}
          </View>
        ) : filteredSortedRows.length === 0 ? (
          <View style={styles.emptySheetBox}>
            <Text style={styles.emptyMsg}>No rows match current filter.</Text>
          </View>
        ) : Platform.OS === "web" ? (
          <div style={{ overflowX: "auto", width: "100%" }}>
            {activeSheet !== "mixed" ? (
              <table style={webTableStyle}>
                <thead>
                  <tr style={webTheadRowStyle}>
                    <th
                      onClick={() => handleSortClick("player")}
                      style={{ ...webThStyle, cursor: "pointer", minWidth: 185 }}
                    >
                      Player{sortArrow("player")}
                    </th>
                    <th style={{ ...webThStyle, width: 58, textAlign: "center" }}>
                      M/W
                    </th>
                    <th
                      onClick={() => handleSortClick("team")}
                      style={{ ...webThStyle, cursor: "pointer", width: 78 }}
                    >
                      Team{sortArrow("team")}
                    </th>
                    <th
                      onClick={() => handleSortClick("ladder")}
                      style={{ ...webThStyle, cursor: "pointer", width: 96 }}
                    >
                      Ladder{sortArrow("ladder")}
                    </th>
                    <th
                      onClick={() => handleSortClick("prior")}
                      style={{ ...webThStyle, cursor: "pointer", width: 78 }}
                    >
                      Prior{sortArrow("prior")}
                    </th>
                    <th
                      onClick={() => handleSortClick("rec")}
                      style={{
                        ...webThStyle,
                        cursor: "pointer",
                        width: 64,
                        textAlign: "center",
                      }}
                      title="Recommended rating — hover cells for formula & hints, click pill to apply"
                    >
                      Rec{sortArrow("rec")}
                    </th>
                    <th
                      onClick={() => handleSortClick("final")}
                      style={{ ...webThStyle, cursor: "pointer", width: 82 }}
                    >
                      Final{sortArrow("final")}
                    </th>
                    <th style={{ ...webThStyle, minWidth: 180 }}>
                      Note / Override Reason
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {filteredSortedRows.map((row, rowIdx) => {
                    const comp = row.competitor;
                    const curFinal = optGrades[row.row_key] ?? row.final_grade;
                    const curTeam =
                      comp && comp.id in optTeams
                        ? optTeams[comp.id]
                        : comp?.club_team_tier ?? null;
                    const curGender =
                      comp && comp.id in optGenders
                        ? optGenders[comp.id]
                        : comp?.gender || row.category;
                    const curNote = draftNotes[row.row_key] ?? row.override_reason ?? "";
                    const teamSelectVal =
                      curTeam === null || curTeam === undefined ? "" : String(curTeam);

                    const rec = row.suggested_grade || "TBC";
                    const canApplyRec = rec !== "TBC" && curFinal !== rec;
                    const rCol = recStyle(row.confidence, rec === "TBC");
                    const isEven = rowIdx % 2 === 1;

                    const playerTitle = [
                      comp?.display_name || row.display_label,
                      comp?.coach_notes ? `Coach notes: ${comp.coach_notes}` : null,
                    ]
                      .filter(Boolean)
                      .join("\n");

                    const auditTitle = row.overridden_by
                      ? `Last updated by ${row.overridden_by}${
                          row.overridden_at ? ` (${formatShortDate(row.overridden_at)})` : ""
                        }`
                      : "Select final grade (auto-saves immediately)";

                    const delta = row.signals.ladder_div_delta;

                    return (
                      <tr
                        key={row.row_key}
                        style={{
                          backgroundColor: isEven ? "#F8FAFC" : "#FFFFFF",
                          borderBottom: "1px solid #E2E8F0",
                        }}
                      >
                        <td style={webTdStyle} title={playerTitle}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <span style={{ fontWeight: 700, color: "#0F172A" }}>
                              {row.display_label}
                            </span>
                            {row.is_new_player ? (
                              <span style={miniTagStyle("#FEF3C7", "#92400E")}>
                                NEW
                              </span>
                            ) : null}
                          </div>
                        </td>

                        <td style={{ ...webTdStyle, textAlign: "center" }}>
                          {comp ? (
                            <select
                              value={curGender}
                              onChange={(e) => handleSetGender(comp.id, e.target.value)}
                              style={{
                                ...compactSelectStyle,
                                minWidth: 50,
                                textAlign: "center",
                                backgroundColor: !curGender ? "#FEF3C7" : "#FFFFFF",
                              }}
                              title="Men / Women category"
                            >
                              <option value="men">M</option>
                              <option value="women">W</option>
                            </select>
                          ) : (
                            "—"
                          )}
                        </td>

                        <td style={webTdStyle}>
                          {comp ? (
                            <select
                              value={teamSelectVal}
                              onChange={(e) => handleSetTeam(comp.id, e.target.value)}
                              style={{
                                ...compactSelectStyle,
                                minWidth: 66,
                                backgroundColor:
                                  teamSelectVal === "" && activeSheet === "women"
                                    ? "#FEF3C7"
                                    : "#FFFFFF",
                              }}
                              title="Club Team tier (drives Women's rating)"
                            >
                              <option value="">—</option>
                              <option value="1">T1</option>
                              <option value="2">T2</option>
                              <option value="3">T3</option>
                              <option value="4">T4</option>
                              <option value="5">T5</option>
                              <option value="6">T6</option>
                              <option value="0">Soc</option>
                            </select>
                          ) : (
                            "—"
                          )}
                        </td>

                        <td
                          style={{ ...webTdStyle, color: "#334155", whiteSpace: "nowrap" }}
                          title={buildLadderTooltip(row)}
                        >
                          {row.signals.ladder_division ? (
                            <span>
                              Div {row.signals.ladder_division}
                              {delta !== null && delta !== undefined && delta !== 0 ? (
                                <span
                                  style={{
                                    marginLeft: 4,
                                    fontSize: 11,
                                    fontWeight: 800,
                                    color: delta < 0 ? "#15803D" : "#B91C1C",
                                  }}
                                >
                                  {delta < 0 ? `↑${-delta}` : `↓${delta}`}
                                </span>
                              ) : null}
                            </span>
                          ) : (
                            <span style={{ color: "#94A3B8" }}>—</span>
                          )}
                        </td>

                        <td
                          style={{ ...webTdStyle, color: "#334155", whiteSpace: "nowrap" }}
                          title={buildPriorTooltip(row)}
                        >
                          {row.signals.prior_brookside_grade ? (
                            <span>
                              <strong>{row.signals.prior_brookside_grade}</strong>{" "}
                              <span style={{ color: "#64748B", fontSize: 11 }}>
                                &apos;{String(row.signals.prior_brookside_year ?? "").slice(-2)}
                              </span>
                              {row.signals.prior_brookside_finish ||
                              row.signals.prior_champs_finish ? (
                                <span style={{ color: "#B45309", marginLeft: 2 }}>★</span>
                              ) : null}
                            </span>
                          ) : row.signals.prior_champs_finish ? (
                            <span style={{ color: "#B45309", fontWeight: 700 }}>★ Ch</span>
                          ) : (
                            <span style={{ color: "#94A3B8" }}>—</span>
                          )}
                        </td>

                        <td style={{ ...webTdStyle, textAlign: "center" }}>
                          <span
                            onClick={
                              canApplyRec
                                ? () => handleSetGrade(row, rec)
                                : undefined
                            }
                            title={buildRecTooltip(row, curFinal)}
                            style={{
                              display: "inline-block",
                              padding: "2px 8px",
                              borderRadius: 5,
                              fontSize: 12,
                              fontWeight: 800,
                              backgroundColor: rCol.bg,
                              color: rCol.text,
                              border: `1px solid ${rCol.border}`,
                              cursor: canApplyRec ? "pointer" : "default",
                              userSelect: "none",
                            }}
                          >
                            {rec === "TBC" ? "—" : rec}
                          </span>
                        </td>

                        <td style={webTdStyle} title={auditTitle}>
                          <select
                            value={curFinal}
                            onChange={(e) => handleSetGrade(row, e.target.value)}
                            style={renderSelectBoxStyle(curFinal, rec)}
                          >
                            {gradeOptions.map((g) => (
                              <option key={g} value={g}>
                                {g}
                              </option>
                            ))}
                          </select>
                        </td>

                        <td style={webTdStyle}>
                          <input
                            type="text"
                            value={curNote}
                            placeholder="Note…"
                            onChange={(e) =>
                              setDraftNotes((prev) => ({
                                ...prev,
                                [row.row_key]: e.target.value,
                              }))
                            }
                            onBlur={() => {
                              const trimmed = curNote.trim();
                              const orig = (row.override_reason || "").trim();
                              if (trimmed !== orig) {
                                saveRatingMutation.mutate({
                                  row,
                                  grade: curFinal,
                                  overrideReason: trimmed,
                                });
                              }
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                (e.currentTarget as HTMLInputElement).blur();
                              }
                            }}
                            style={inlineNoteInputStyle}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : (
              /* Mixed Doubles Spreadsheet Table */
              <table style={webTableStyle}>
                <thead>
                  <tr style={webTheadRowStyle}>
                    <th
                      onClick={() => handleSortClick("player")}
                      style={{ ...webThStyle, cursor: "pointer", minWidth: 170 }}
                    >
                      Mixed Pair{sortArrow("player")}
                    </th>
                    <th style={{ ...webThStyle, minWidth: 125 }}>Man</th>
                    <th style={{ ...webThStyle, minWidth: 125 }}>Woman</th>
                    <th
                      onClick={() => handleSortClick("prior")}
                      style={{ ...webThStyle, cursor: "pointer", width: 72 }}
                    >
                      Prior{sortArrow("prior")}
                    </th>
                    <th
                      onClick={() => handleSortClick("rec")}
                      style={{
                        ...webThStyle,
                        cursor: "pointer",
                        width: 60,
                        textAlign: "center",
                      }}
                      title="Mixed formula recommendation — hover for details, click pill to apply"
                    >
                      Rec{sortArrow("rec")}
                    </th>
                    <th
                      onClick={() => handleSortClick("final")}
                      style={{ ...webThStyle, cursor: "pointer", width: 78 }}
                    >
                      Final{sortArrow("final")}
                    </th>
                    <th style={{ ...webThStyle, minWidth: 130 }}>
                      Note / Override Reason
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {filteredSortedRows.map((row, rowIdx) => {
                    const curFinal = optGrades[row.row_key] ?? row.final_grade;
                    const curNote = draftNotes[row.row_key] ?? row.override_reason ?? "";
                    const rec = row.suggested_grade || "TBC";
                    const canApplyRec = rec !== "TBC" && curFinal !== rec;
                    const rCol = recStyle(row.confidence, rec === "TBC");
                    const isEven = rowIdx % 2 === 1;
                    const { man, woman } = resolveMixedPair(row);
                    const unresolvedPartners = [row.competitor_a, row.competitor_b].filter(
                      (p): p is OrganiserCompetitorOut =>
                        Boolean(p && !(p.id in optGenders ? optGenders[p.id] : p.gender))
                    );

                    return (
                      <tr
                        key={row.row_key}
                        style={{
                          backgroundColor: isEven ? "#F8FAFC" : "#FFFFFF",
                          borderBottom: "1px solid #E2E8F0",
                        }}
                      >
                        <td style={webTdStyle}>
                          <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                            <span style={{ fontWeight: 700, color: "#0F172A" }}>
                              {row.display_label}
                            </span>
                            {unresolvedPartners.length > 0 ? (
                              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                                {unresolvedPartners.map((p) => (
                                  <span
                                    key={p.id}
                                    style={{
                                      display: "inline-flex",
                                      alignItems: "center",
                                      gap: 3,
                                      fontSize: 11,
                                      color: "#92400E",
                                      backgroundColor: "#FEF3C7",
                                      padding: "1px 4px",
                                      borderRadius: 4,
                                    }}
                                  >
                                    {p.display_name}:
                                    <select
                                      value=""
                                      onChange={(e) => {
                                        if (e.target.value) {
                                          handleSetGender(p.id, e.target.value);
                                        }
                                      }}
                                      style={{ fontSize: 11, border: "none", background: "transparent", fontWeight: 700 }}
                                    >
                                      <option value="">?</option>
                                      <option value="men">M</option>
                                      <option value="women">W</option>
                                    </select>
                                  </span>
                                ))}
                              </div>
                            ) : null}
                          </div>
                        </td>

                        <td style={{ ...webTdStyle, color: "#1E293B" }}>
                          {renderMixedPartnerLabel(man)}
                        </td>

                        <td style={{ ...webTdStyle, color: "#1E293B" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
                            <span>{renderMixedPartnerLabel(woman)}</span>
                            {row.woman_a_override_indicator ? (
                              <span
                                title="Woman is Grade A / A* — check manual Mixed override (typically 1–2 steps stronger)"
                                style={miniTagStyle("#FEE2E2", "#991B1B")}
                              >
                                A!
                              </span>
                            ) : null}
                          </div>
                        </td>

                        <td style={{ ...webTdStyle, color: "#334155" }}>
                          {row.signals.prior_brookside_grade ? (
                            <span>
                              <strong>{row.signals.prior_brookside_grade}</strong>{" "}
                              <span style={{ color: "#64748B", fontSize: 11 }}>
                                &apos;{String(row.signals.prior_brookside_year ?? "").slice(-2)}
                              </span>
                            </span>
                          ) : (
                            <span style={{ color: "#94A3B8" }}>—</span>
                          )}
                        </td>

                        <td style={{ ...webTdStyle, textAlign: "center" }}>
                          <span
                            onClick={
                              canApplyRec
                                ? () => handleSetGrade(row, rec)
                                : undefined
                            }
                            title={buildRecTooltip(row, curFinal)}
                            style={{
                              display: "inline-block",
                              padding: "2px 8px",
                              borderRadius: 5,
                              fontSize: 12,
                              fontWeight: 800,
                              backgroundColor: rCol.bg,
                              color: rCol.text,
                              border: `1px solid ${rCol.border}`,
                              cursor: canApplyRec ? "pointer" : "default",
                              userSelect: "none",
                            }}
                          >
                            {rec === "TBC" ? "—" : rec}
                          </span>
                        </td>

                        <td style={webTdStyle}>
                          <select
                            value={curFinal}
                            onChange={(e) => handleSetGrade(row, e.target.value)}
                            style={renderSelectBoxStyle(curFinal, rec)}
                          >
                            {gradeOptions.map((g) => (
                              <option key={g} value={g}>
                                {g}
                              </option>
                            ))}
                          </select>
                        </td>

                        <td style={webTdStyle}>
                          <input
                            type="text"
                            value={curNote}
                            placeholder="Note…"
                            onChange={(e) =>
                              setDraftNotes((prev) => ({
                                ...prev,
                                [row.row_key]: e.target.value,
                              }))
                            }
                            onBlur={() => {
                              const trimmed = curNote.trim();
                              const orig = (row.override_reason || "").trim();
                              if (trimmed !== orig) {
                                saveRatingMutation.mutate({
                                  row,
                                  grade: curFinal,
                                  overrideReason: trimmed,
                                });
                              }
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                (e.currentTarget as HTMLInputElement).blur();
                              }
                            }}
                            style={inlineNoteInputStyle}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        ) : (
          /* Compact Native Mobile Fallback */
          <View style={styles.nativeFallbackList}>
            {filteredSortedRows.map((row) => {
              const curFinal = optGrades[row.row_key] ?? row.final_grade;
              return (
                <View key={row.row_key} style={styles.nativeRow}>
                  <View style={{ flex: 1 }}>
                    <Text style={styles.nativeName}>{row.display_label}</Text>
                    <Text style={styles.nativeSub}>{row.formula_summary}</Text>
                  </View>
                  <Badge
                    label={`Rec ${row.suggested_grade}`}
                    variant={row.confidence === "high" ? "green" : "amber"}
                  />
                  <Badge
                    label={curFinal}
                    variant={curFinal === "TBC" ? "danger" : "navy"}
                  />
                </View>
              );
            })}
          </View>
        )}
      </Card>

      {/* Collapsible Historical TBC Placeholder Draw Slots Strip (hidden if none) */}
      {placeholderEntrants.length > 0 ? (
        <View style={styles.placeholderBox}>
          <Pressable
            onPress={() => setShowPlaceholders((v) => !v)}
            style={styles.placeholderToggle}
          >
            <Text style={styles.placeholderToggleText}>
              ⚠ {placeholderEntrants.length} historical TBC placeholder / unlinked
              draw slot(s) {showPlaceholders ? "▴" : "▾"}
            </Text>
          </Pressable>
          {showPlaceholders ? (
            <View style={styles.placeholderList}>
              {placeholderEntrants.map((ent) => (
                <View key={ent.entrant_id} style={styles.placeholderRow}>
                  <Text style={styles.placeholderMeta}>{ent.draw_name}</Text>
                  <Text style={styles.placeholderName}>{ent.display_label}</Text>
                  <View style={{ flexDirection: "row", gap: 6 }}>
                    {ent.members.map((m) => (
                      <Pressable
                        key={m.slot}
                        onPress={() => {
                          setLinkQuery(m.is_tbc_placeholder ? "" : m.raw_name);
                          setLinkTarget({ entrant: ent, slot: m.slot });
                        }}
                        style={styles.linkSlotBtn}
                      >
                        <Text style={styles.linkSlotBtnText}>
                          Link Slot {m.slot}
                        </Text>
                      </Pressable>
                    ))}
                  </View>
                </View>
              ))}
            </View>
          ) : null}
        </View>
      ) : null}

      {/* Compact Link Placeholder Modal */}
      <Modal
        visible={Boolean(linkTarget)}
        transparent
        animationType="fade"
        onRequestClose={() => setLinkTarget(null)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setLinkTarget(null)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                Link Player to Slot {linkTarget?.slot} ({linkTarget?.entrant.draw_name})
              </Text>
              <Pressable onPress={() => setLinkTarget(null)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            <TextInput
              value={linkQuery}
              onChangeText={setLinkQuery}
              placeholder="Search competitor or ladder player…"
              placeholderTextColor={colors.textMuted}
              style={styles.modalInput}
              autoFocus
            />

            <ScrollView style={{ maxHeight: 180 }}>
              {linkQuery.trim().length < 2 ? (
                <Text style={styles.modalHint}>
                  Type at least 2 characters to search.
                </Text>
              ) : linkSearchQuery.isLoading ? (
                <ActivityIndicator size="small" color={colors.navy} />
              ) : (linkSearchQuery.data ?? []).length === 0 ? (
                <Text style={styles.modalHint}>No existing matches.</Text>
              ) : (
                (linkSearchQuery.data ?? []).map((opt: OrganiserPeopleSearchOptionOut) => (
                  <Pressable
                    key={`${opt.kind}-${opt.competitor_id ?? opt.ladder_player_id}`}
                    onPress={() => {
                      if (!linkTarget) return;
                      linkEntrantMutation.mutate({
                        entrant: linkTarget.entrant,
                        slot: linkTarget.slot,
                        choice: {
                          competitor_id: opt.competitor_id ?? null,
                          ladder_player_id: opt.ladder_player_id ?? null,
                          raw_name: opt.display_name,
                        },
                      });
                    }}
                    style={styles.searchOptRow}
                  >
                    <Text style={styles.searchOptName}>{opt.display_name}</Text>
                    <Text style={styles.searchOptMeta}>
                      {opt.competitor_id ? "Competitor" : "Ladder"}
                      {opt.latest_ladder_div ? ` · Div ${opt.latest_ladder_div}` : ""}
                    </Text>
                  </Pressable>
                ))
              )}
            </ScrollView>

            <View style={styles.modalCreateBox}>
              <Text style={styles.modalSubTitle}>Or Create New</Text>
              <View style={{ flexDirection: "row", gap: 6 }}>
                <TextInput
                  value={newFirst}
                  onChangeText={setNewFirst}
                  placeholder="First"
                  placeholderTextColor={colors.textMuted}
                  style={styles.modalInput}
                />
                <TextInput
                  value={newLast}
                  onChangeText={setNewLast}
                  placeholder="Last"
                  placeholderTextColor={colors.textMuted}
                  style={styles.modalInput}
                />
              </View>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                {(["men", "women"] as const).map((g) => (
                  <Pressable
                    key={g}
                    onPress={() => setNewGender((v) => (v === g ? "" : g))}
                    style={[
                      styles.chipFilter,
                      newGender === g && styles.chipFilterActive,
                    ]}
                  >
                    <Text
                      style={[
                        styles.chipFilterText,
                        newGender === g && styles.chipFilterTextActive,
                      ]}
                    >
                      {g === "men" ? "Men" : "Women"}
                    </Text>
                  </Pressable>
                ))}
                <Button
                  label="Create & Link"
                  size="sm"
                  disabled={!newFirst.trim()}
                  loading={linkEntrantMutation.isPending}
                  onPress={async () => {
                    if (!linkTarget) return;
                    const f = newFirst.trim();
                    const l = newLast.trim();
                    let compId: number | undefined;
                    if (newGender) {
                      const { data } = await apiClient.POST(
                        "/v1/competitions/organiser/competitors/",
                        {
                          body: {
                            first_name: f,
                            last_name: l,
                            gender: newGender,
                            coach_notes: "",
                          },
                        }
                      );
                      if (data?.id) compId = data.id;
                    }
                    linkEntrantMutation.mutate({
                      entrant: linkTarget.entrant,
                      slot: linkTarget.slot,
                      choice: compId
                        ? { competitor_id: compId, raw_name: `${f} ${l}`.trim() }
                        : { raw_name: `${f} ${l}`.trim() },
                    });
                  }}
                />
              </View>
            </View>
          </Pressable>
        </Pressable>
      </Modal>
    </View>
  );
}

const webTableStyle: React.CSSProperties = {
  width: "100%",
  borderCollapse: "collapse",
  fontSize: 13,
  fontFamily: "system-ui, -apple-system, sans-serif",
};

const webTheadRowStyle: React.CSSProperties = {
  backgroundColor: "#F1F5F9",
  borderBottom: "2px solid #CBD5E1",
};

const webThStyle: React.CSSProperties = {
  textAlign: "left",
  padding: "6px 7px",
  fontSize: 11,
  fontWeight: 800,
  textTransform: "uppercase",
  letterSpacing: 0.4,
  color: "#475569",
  whiteSpace: "nowrap",
  userSelect: "none",
};

const webTdStyle: React.CSSProperties = {
  padding: "2px 7px",
  verticalAlign: "middle",
  height: 34,
};

const compactSelectStyle: React.CSSProperties = {
  boxSizing: "border-box",
  fontSize: 12,
  fontWeight: 700,
  color: "#0F172A",
  padding: "3px 4px",
  borderRadius: 5,
  border: "1px solid #CBD5E1",
  cursor: "pointer",
};

const inlineNoteInputStyle: React.CSSProperties = {
  boxSizing: "border-box",
  width: "100%",
  minWidth: 120,
  fontSize: 12,
  color: "#1E293B",
  padding: "3px 6px",
  borderRadius: 4,
  border: "1px solid transparent",
  backgroundColor: "transparent",
  outline: "none",
};

function miniTagStyle(bg: string, fg: string): React.CSSProperties {
  return {
    fontSize: 10,
    fontWeight: 800,
    padding: "1px 5px",
    borderRadius: 4,
    backgroundColor: bg,
    color: fg,
  };
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.sm,
  },
  genderBanner: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: spacing.sm,
    paddingVertical: 7,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: "#FCD34D",
    backgroundColor: "#FFFBEB",
  },
  genderBannerLabel: {
    fontSize: 12,
    fontWeight: "800",
    color: "#92400E",
  },
  genderChipsWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  genderChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 7,
    paddingVertical: 3,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: "#FDE68A",
    backgroundColor: colors.white,
  },
  genderChipName: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.text,
  },
  genderQuickBtn: {
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: 4,
    backgroundColor: colors.clubBlueSoft,
  },
  genderQuickBtnText: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.navy,
  },
  genderMoreText: {
    fontSize: 12,
    fontWeight: "700",
    color: "#92400E",
  },
  sheetCard: {
    padding: 0,
    overflow: "hidden",
  },
  sheetHeaderBar: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.surface,
    gap: spacing.sm,
  },
  sheetTabsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  sheetTab: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  sheetTabText: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.textSecondary,
  },
  sheetTabTextActive: {
    color: colors.white,
  },
  tbcMiniPill: {
    paddingHorizontal: 6,
    paddingVertical: 1,
    borderRadius: 10,
    backgroundColor: "#FEF3C7",
  },
  tbcMiniPillOnActive: {
    backgroundColor: "rgba(255,255,255,0.22)",
  },
  tbcMiniPillText: {
    fontSize: 11,
    fontWeight: "800",
    color: "#92400E",
  },
  tbcMiniPillTextOnActive: {
    color: colors.white,
  },
  sheetToolsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  searchWrap: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    minWidth: 200,
    maxWidth: 260,
    flex: 1,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.sm,
    backgroundColor: colors.bg,
    paddingHorizontal: 8,
    paddingVertical: 5,
  },
  searchInput: {
    flex: 1,
    fontSize: 12,
    color: colors.text,
  },
  chipFilter: {
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.bg,
  },
  chipFilterActive: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  chipFilterText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  chipFilterTextActive: {
    color: colors.white,
  },
  rightMetaGroup: {
    marginLeft: "auto",
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
  },
  saveStatusText: {
    fontSize: 12,
    fontWeight: "700",
  },
  fillRecBtn: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.sm,
    backgroundColor: "#DCFCE7",
    borderWidth: 1,
    borderColor: "#86EFAC",
  },
  fillRecBtnText: {
    fontSize: 12,
    fontWeight: "800",
    color: "#166534",
  },
  addLinkBtn: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  addLinkBtnText: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.navy,
  },
  emptySheetBox: {
    padding: spacing.lg,
  },
  emptyInline: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  emptyMsg: {
    fontSize: 13,
    color: colors.textMuted,
  },
  nativeFallbackList: {
    gap: 1,
    backgroundColor: colors.border,
  },
  nativeRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    padding: spacing.sm,
    backgroundColor: colors.surface,
  },
  nativeName: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
  },
  nativeSub: {
    fontSize: 11,
    color: colors.textMuted,
  },
  placeholderBox: {
    borderWidth: 1,
    borderColor: "#FDE68A",
    borderRadius: radii.md,
    backgroundColor: "#FFFBEB",
    overflow: "hidden",
  },
  placeholderToggle: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  placeholderToggleText: {
    fontSize: 12,
    fontWeight: "800",
    color: "#92400E",
  },
  placeholderList: {
    borderTopWidth: 1,
    borderTopColor: "#FDE68A",
    padding: spacing.sm,
    gap: 6,
    backgroundColor: colors.surface,
  },
  placeholderRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
  },
  placeholderMeta: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    minWidth: 140,
  },
  placeholderName: {
    flex: 1,
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  linkSlotBtn: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.clubBlue,
    backgroundColor: colors.clubBlueSoft,
  },
  linkSlotBtnText: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.navy,
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(15, 23, 42, 0.52)",
    justifyContent: "center",
    alignItems: "center",
    padding: spacing.lg,
  },
  modalCard: {
    width: "100%",
    maxWidth: 460,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.md,
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  modalTitle: {
    flex: 1,
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
  },
  modalInput: {
    flex: 1,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.sm,
    backgroundColor: colors.bg,
    paddingHorizontal: 9,
    paddingVertical: 7,
    fontSize: 13,
    color: colors.text,
  },
  modalHint: {
    fontSize: 12,
    color: colors.textMuted,
    paddingVertical: spacing.xs,
  },
  searchOptRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingVertical: 7,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  searchOptName: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  searchOptMeta: {
    fontSize: 11,
    color: colors.textMuted,
  },
  modalCreateBox: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.sm,
    gap: 8,
  },
  modalSubTitle: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.text,
  },
});
