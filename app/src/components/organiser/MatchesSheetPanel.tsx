import { useMutation, useQuery } from "@tanstack/react-query";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";

import { apiClient, extractApiError } from "../../api/client";
import type {
  OrganiserDrawMetaOut,
  OrganiserMatchQueueItemOut,
} from "../../api/types";
import {
  BROOKSIDE_THEME,
  type CompetitionTheme,
} from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Card, EmptyState, LoadingState } from "../ui";

type MatchFilter = "all_pending" | "unrecorded" | "missing_score" | "browse_draw";

export function MatchesSheetPanel({
  competitionSlug = "brookside",
  competitionName = "Brookside",
  hasHandicap = true,
  theme = BROOKSIDE_THEME,
  year,
  matchesQueue,
  draws,
  onWorkspaceChanged,
}: {
  competitionSlug?: string;
  competitionName?: string;
  hasHandicap?: boolean;
  theme?: CompetitionTheme;
  year: number;
  matchesQueue: OrganiserMatchQueueItemOut[];
  draws: OrganiserDrawMetaOut[];
  onWorkspaceChanged: () => void;
}) {
  const [matchFilter, setMatchFilter] = useState<MatchFilter>("all_pending");
  const [selectedDrawSlug, setSelectedDrawSlug] = useState<string>(
    draws[0]?.slug ?? ""
  );
  const [drafts, setDrafts] = useState<
    Record<
      number,
      {
        winnerId: number | null;
        outcomeType: string;
        rawScore: string;
        playedAt: string;
      }
    >
  >({});
  const [saveState, setSaveState] = useState<{
    kind: "saving" | "ok" | "err";
    text: string;
  } | null>(null);
  const clearRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    setDrafts({});
    if (draws.length > 0 && !draws.some((d) => d.slug === selectedDrawSlug)) {
      setSelectedDrawSlug(draws[0].slug);
    }
  }, [year, draws, selectedDrawSlug]);

  useEffect(() => {
    return () => {
      if (clearRef.current) clearTimeout(clearRef.current);
    };
  }, []);

  const flashSaved = (text: string) => {
    if (clearRef.current) clearTimeout(clearRef.current);
    setSaveState({ kind: "ok", text });
    clearRef.current = setTimeout(() => setSaveState(null), 2600);
  };

  const drawMatchesQuery = useQuery({
    queryKey: ["organiser-matches-sheet", competitionSlug, year, selectedDrawSlug],
    enabled: Boolean(matchFilter === "browse_draw" && selectedDrawSlug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/matches/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: selectedDrawSlug,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not load draw matches."));
      }
      return data;
    },
  });

  const updateMatchMutation = useMutation({
    mutationFn: async ({
      matchId,
      winnerId,
      outcomeType,
      rawScore,
      playedAt,
    }: {
      matchId: number;
      winnerId: number | null;
      outcomeType: string;
      rawScore: string;
      playedAt: string;
    }) => {
      setSaveState({ kind: "saving", text: "Saving match…" });
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/matches/{match_id}/",
        {
          params: { path: { match_id: matchId } },
          body: {
            winner_id: winnerId,
            clear_winner: winnerId === null,
            outcome_type: outcomeType,
            raw_score: rawScore,
            played_at: playedAt.trim() ? playedAt.trim() : null,
            clear_played_at: !playedAt.trim(),
            propagate_to_next_round: true,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update match."));
      }
      return data;
    },
    onSuccess: (res) => {
      const warn =
        res.score_warnings.length > 0
          ? ` (⚠ ${res.score_warnings.join(" ")})`
          : "";
      const prop =
        res.propagated_match_ids.length > 0
          ? ` · Advanced → ${res.propagated_match_ids.length}`
          : "";
      flashSaved(`Saved ${res.match.draw_name} ${res.match.round_name}${prop}${warn}`);
      onWorkspaceChanged();
      if (matchFilter === "browse_draw") {
        void drawMatchesQuery.refetch();
      }
    },
    onError: (err: Error) => {
      setSaveState({ kind: "err", text: err.message });
    },
  });

  const unrecordedCount = useMemo(
    () => matchesQueue.filter((m) => m.queue_reason === "unrecorded_winner").length,
    [matchesQueue]
  );
  const missingScoreCount = useMemo(
    () => matchesQueue.filter((m) => m.queue_reason === "missing_score").length,
    [matchesQueue]
  );

  const visibleMatches = useMemo(() => {
    if (matchFilter === "browse_draw") {
      return drawMatchesQuery.data?.matches ?? [];
    }
    if (matchFilter === "unrecorded") {
      return matchesQueue.filter((m) => m.queue_reason === "unrecorded_winner");
    }
    if (matchFilter === "missing_score") {
      return matchesQueue.filter((m) => m.queue_reason === "missing_score");
    }
    return matchesQueue;
  }, [matchFilter, matchesQueue, drawMatchesQuery.data?.matches]);

  const getDraft = (m: OrganiserMatchQueueItemOut) =>
    drafts[m.match_id] ?? {
      winnerId: m.winner_id ?? null,
      outcomeType: m.outcome_type || "unplayed",
      rawScore: m.raw_score || "",
      playedAt: m.played_at || "",
    };

  const commitRow = (
    m: OrganiserMatchQueueItemOut,
    patch: Partial<{
      winnerId: number | null;
      outcomeType: string;
      rawScore: string;
      playedAt: string;
    }>
  ) => {
    const cur = getDraft(m);
    const next = { ...cur, ...patch };
    setDrafts((prev) => ({ ...prev, [m.match_id]: next }));
    updateMatchMutation.mutate({
      matchId: m.match_id,
      winnerId: next.winnerId,
      outcomeType: next.outcomeType,
      rawScore: next.rawScore,
      playedAt: next.playedAt,
    });
  };

  return (
    <Card style={styles.sheetCard}>
      <View style={styles.toolbar}>
        <View style={styles.filterPills}>
          {(
            [
              { id: "all_pending", label: `Pending (${matchesQueue.length})` },
              { id: "unrecorded", label: `No Winner (${unrecordedCount})` },
              { id: "missing_score", label: `No Score (${missingScoreCount})` },
              { id: "browse_draw", label: "Browse Draw" },
            ] as const
          ).map((f) => {
            const active = matchFilter === f.id;
            return (
              <Pressable
                key={f.id}
                onPress={() => setMatchFilter(f.id)}
                style={[
                  styles.filterPill,
                  active && {
                    backgroundColor: theme.primary,
                    borderColor: theme.primary,
                  },
                ]}
              >
                <Text
                  style={[
                    styles.filterPillText,
                    active && styles.filterPillTextActive,
                  ]}
                >
                  {f.label}
                </Text>
              </Pressable>
            );
          })}

          {matchFilter === "browse_draw" && draws.length > 0 && Platform.OS === "web" ? (
            <select
              value={selectedDrawSlug}
              onChange={(e) => setSelectedDrawSlug(e.target.value)}
              style={{
                fontSize: 12,
                fontWeight: 700,
                padding: "4px 8px",
                borderRadius: 5,
                border: "1px solid #CBD5E1",
                backgroundColor: "#FFFFFF",
                color: "#0F172A",
              }}
            >
              {draws.map((d) => (
                <option key={d.id} value={d.slug}>
                  {d.name} ({d.matches_count})
                </option>
              ))}
            </select>
          ) : null}
        </View>

        {saveState ? (
          <Text
            style={[
              styles.saveStatus,
              saveState.kind === "err"
                ? { color: colors.danger }
                : saveState.kind === "ok"
                ? { color: colors.courtGreen }
                : { color: colors.textMuted },
            ]}
          >
            {saveState.text}
          </Text>
        ) : null}
      </View>

      {matchFilter === "browse_draw" && drawMatchesQuery.isLoading ? (
        <View style={{ padding: spacing.lg }}>
          <LoadingState label="Loading draw matches…" />
        </View>
      ) : visibleMatches.length === 0 ? (
        <View style={{ padding: spacing.lg }}>
          <EmptyState
            title="No Matches to Fill In"
            message={`No pending matches in this filter for ${competitionName} ${year}. Use "Browse Draw" to view or edit decided matches.`}
          />
        </View>
      ) : Platform.OS === "web" ? (
        <div style={{ overflowX: "auto", width: "100%" }}>
          <table style={tableStyle}>
            <thead>
              <tr style={theadRowStyle}>
                <th style={thStyle}>Draw</th>
                <th style={thStyle}>Round</th>
                <th style={{ ...thStyle, minWidth: 120 }}>Side A</th>
                <th style={{ ...thStyle, minWidth: 120 }}>Side B</th>
                <th style={{ ...thStyle, width: 148 }}>Winner</th>
                <th style={{ ...thStyle, width: 96 }}>Outcome</th>
                <th style={{ ...thStyle, width: 96 }}>Score</th>
                <th style={{ ...thStyle, width: 102 }}>Played</th>
              </tr>
            </thead>
            <tbody>
              {visibleMatches.map((m, idx) => {
                const draft = getDraft(m);
                const isBye = m.outcome_type === "bye";
                const canPickWinner =
                  !isBye &&
                  !m.awaiting_feeder &&
                  Boolean(m.entrant_a_id && m.entrant_b_id);
                const isEven = idx % 2 === 1;
                const needsWin = !isBye && !m.awaiting_feeder && draft.winnerId === null;

                return (
                  <tr
                    key={m.match_id}
                    style={{
                      backgroundColor: isEven ? "#F8FAFC" : "#FFFFFF",
                      borderBottom: "1px solid #E2E8F0",
                    }}
                  >
                    <td style={{ ...tdStyle, fontWeight: 700, color: "#0F172A", whiteSpace: "nowrap" }}>
                      {m.draw_name}
                    </td>
                    <td
                      style={{ ...tdStyle, color: "#475569", whiteSpace: "nowrap" }}
                      title={
                        m.round_deadline_date
                          ? `Play by ${m.round_deadline_date}`
                          : undefined
                      }
                    >
                      <div>{m.round_name}</div>
                      {m.round_deadline_date ? (
                        <div style={{ fontSize: 10, color: "#64748B", fontWeight: 600 }}>
                          by {m.round_deadline_date}
                        </div>
                      ) : null}
                    </td>
                    <td
                      style={{
                        ...tdStyle,
                        fontWeight:
                          draft.winnerId && draft.winnerId === m.entrant_a_id
                            ? 800
                            : 500,
                        color:
                          draft.winnerId && draft.winnerId === m.entrant_a_id
                            ? "#166534"
                            : m.entrant_a_id
                            ? "#0F172A"
                            : "#94A3B8",
                      }}
                    >
                      {m.entrant_a_label}
                      {hasHandicap && m.entrant_a_grade
                        ? ` (${m.entrant_a_grade})`
                        : ""}
                    </td>
                    <td
                      style={{
                        ...tdStyle,
                        fontWeight:
                          draft.winnerId && draft.winnerId === m.entrant_b_id
                            ? 800
                            : 500,
                        color:
                          draft.winnerId && draft.winnerId === m.entrant_b_id
                            ? "#166534"
                            : m.entrant_b_id
                            ? "#0F172A"
                            : "#94A3B8",
                      }}
                    >
                      {m.entrant_b_label}
                      {hasHandicap && m.entrant_b_grade
                        ? ` (${m.entrant_b_grade})`
                        : ""}
                    </td>
                    <td style={tdStyle}>
                      {isBye ? (
                        <span style={{ color: "#64748B", fontWeight: 700 }}>BYE</span>
                      ) : (
                        <select
                          disabled={!canPickWinner}
                          value={draft.winnerId ? String(draft.winnerId) : ""}
                          onChange={(e) => {
                            const val = e.target.value ? Number(e.target.value) : null;
                            const nextOutcome =
                              val !== null && draft.outcomeType === "unplayed"
                                ? "completed"
                                : val === null
                                ? "unplayed"
                                : draft.outcomeType;
                            commitRow(m, { winnerId: val, outcomeType: nextOutcome });
                          }}
                          style={{
                            ...cellSelectStyle,
                            width: "100%",
                            maxWidth: 190,
                            backgroundColor: needsWin ? "#FEF3C7" : "#FFFFFF",
                            borderColor: needsWin ? "#F59E0B" : "#CBD5E1",
                          }}
                        >
                          <option value="">
                            {m.awaiting_feeder
                              ? "— Awaiting feeder —"
                              : canPickWinner
                              ? "— Pick winner —"
                              : "TBD"}
                          </option>
                          {m.entrant_a_id ? (
                            <option value={String(m.entrant_a_id)}>
                              A: {m.entrant_a_label}
                            </option>
                          ) : null}
                          {m.entrant_b_id ? (
                            <option value={String(m.entrant_b_id)}>
                              B: {m.entrant_b_label}
                            </option>
                          ) : null}
                        </select>
                      )}
                    </td>
                    <td style={tdStyle}>
                      {isBye ? (
                        "—"
                      ) : (
                        <select
                          value={draft.outcomeType}
                          onChange={(e) =>
                            commitRow(m, { outcomeType: e.target.value })
                          }
                          style={{ ...cellSelectStyle, width: "100%" }}
                        >
                          <option value="unplayed">Unplayed</option>
                          <option value="completed">Completed</option>
                          <option value="walkover">Walkover</option>
                          <option value="retired">Retired</option>
                          <option value="default">Default</option>
                        </select>
                      )}
                    </td>
                    <td style={tdStyle}>
                      {isBye ? (
                        "—"
                      ) : (
                        <input
                          type="text"
                          value={draft.rawScore}
                          placeholder="6-4 6-3"
                          onChange={(e) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [m.match_id]: { ...draft, rawScore: e.target.value },
                            }))
                          }
                          onBlur={() => {
                            if (draft.rawScore !== (m.raw_score || "")) {
                              commitRow(m, { rawScore: draft.rawScore });
                            }
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              (e.currentTarget as HTMLInputElement).blur();
                            }
                          }}
                          style={cellInputStyle}
                        />
                      )}
                    </td>
                    <td style={tdStyle}>
                      {isBye ? (
                        "—"
                      ) : (
                        <input
                          type="text"
                          value={draft.playedAt}
                          placeholder="YYYY-MM-DD"
                          onChange={(e) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [m.match_id]: { ...draft, playedAt: e.target.value },
                            }))
                          }
                          onBlur={() => {
                            if (draft.playedAt !== (m.played_at || "")) {
                              commitRow(m, { playedAt: draft.playedAt });
                            }
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              (e.currentTarget as HTMLInputElement).blur();
                            }
                          }}
                          style={cellInputStyle}
                        />
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <View style={{ padding: spacing.md, gap: 8 }}>
          {visibleMatches.map((m) => (
            <View key={m.match_id} style={styles.nativeRow}>
              <Text style={{ fontWeight: "700", flex: 1 }}>
                {m.draw_name} ({m.round_name}): {m.entrant_a_label} vs{" "}
                {m.entrant_b_label}
              </Text>
              <Badge
                label={m.raw_score || m.outcome_type}
                variant={m.winner_id ? "green" : "amber"}
              />
            </View>
          ))}
        </View>
      )}
    </Card>
  );
}

const tableStyle: React.CSSProperties = {
  width: "100%",
  borderCollapse: "collapse",
  fontSize: 12,
  fontFamily: "system-ui, -apple-system, sans-serif",
};

const theadRowStyle: React.CSSProperties = {
  backgroundColor: "#F1F5F9",
  borderBottom: "2px solid #CBD5E1",
};

const thStyle: React.CSSProperties = {
  textAlign: "left",
  padding: "6px 6px",
  fontSize: 11,
  fontWeight: 800,
  textTransform: "uppercase",
  letterSpacing: 0.4,
  color: "#475569",
  whiteSpace: "nowrap",
};

const tdStyle: React.CSSProperties = {
  padding: "3px 6px",
  verticalAlign: "middle",
  height: 34,
};

const cellSelectStyle: React.CSSProperties = {
  boxSizing: "border-box",
  fontSize: 12,
  fontWeight: 700,
  padding: "4px 4px",
  borderRadius: 5,
  border: "1px solid #CBD5E1",
  color: "#0F172A",
  cursor: "pointer",
};

const cellInputStyle: React.CSSProperties = {
  boxSizing: "border-box",
  width: "100%",
  fontSize: 12,
  padding: "4px 5px",
  borderRadius: 4,
  border: "1px solid #E2E8F0",
  backgroundColor: "#FFFFFF",
  color: "#0F172A",
};

const styles = StyleSheet.create({
  sheetCard: {
    padding: 0,
    overflow: "hidden",
  },
  toolbar: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.surface,
  },
  filterPills: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  filterPill: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.bg,
  },
  filterPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  filterPillTextActive: {
    color: colors.white,
  },
  saveStatus: {
    fontSize: 12,
    fontWeight: "700",
  },
  nativeRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingVertical: 6,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
});
