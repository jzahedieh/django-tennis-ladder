import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import React, { useEffect, useMemo, useState } from "react";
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
  OrganiserCsvDoublesEventPairingOut,
  OrganiserCsvMappingIn,
  OrganiserCsvMemberPreviewOut,
  OrganiserCsvPreviewOut,
  OrganiserCsvRowCommitIn,
  OrganiserCsvRowPreviewOut,
  OrganiserDrawEntrantOptionOut,
  OrganiserDrawMetaOut,
  OrganiserPeopleSearchOptionOut,
} from "../../api/types";
import {
  BROOKSIDE_THEME,
  type CompetitionTheme,
} from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Button, Card, EmptyState, LoadingState } from "../ui";

const EVENTS = [
  {
    key: "mens_singles",
    label: "Men's Singles",
    category: "men",
    isDoubles: false,
  },
  {
    key: "womens_singles",
    label: "Women's Singles",
    category: "women",
    isDoubles: false,
  },
  {
    key: "mens_doubles",
    label: "Men's Doubles",
    category: "men",
    isDoubles: true,
  },
  {
    key: "womens_doubles",
    label: "Women's Doubles",
    category: "women",
    isDoubles: true,
  },
  {
    key: "mixed_doubles",
    label: "Mixed Doubles",
    category: "mixed",
    isDoubles: true,
  },
] as const;

const GRADES = [
  "TBC",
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

type ResolvedMemberChoice = {
  competitor_id: number | null;
  ladder_player_id: number | null;
  raw_name: string;
  label: string;
  create_new?: boolean;
};

type ManualPreviewPair = {
  id: string;
  rowIndexA: number;
  rowIndexB: number;
};

type DoublesEventMeta = {
  label: string;
  kindLabel: string;
  accent: string;
  headerBg: string;
  border: string;
  pillBg: string;
  pillFg: string;
};

const DOUBLES_EVENT_META: Record<string, DoublesEventMeta> = {
  mens_doubles: {
    label: "Men's Doubles",
    kindLabel: "Same-Sex · Men's",
    accent: "#1D4ED8",
    headerBg: "#EFF6FF",
    border: "#BFDBFE",
    pillBg: "#DBEAFE",
    pillFg: "#1E40AF",
  },
  womens_doubles: {
    label: "Women's Doubles",
    kindLabel: "Same-Sex · Women's",
    accent: "#BE185D",
    headerBg: "#FDF2F8",
    border: "#FBCFE8",
    pillBg: "#FCE7F3",
    pillFg: "#9D174D",
  },
  mixed_doubles: {
    label: "Mixed Doubles",
    kindLabel: "Mixed · Man + Woman",
    accent: "#6D28D9",
    headerBg: "#F5F3FF",
    border: "#DDD6FE",
    pillBg: "#EDE9FE",
    pillFg: "#5B21B6",
  },
};

function getDoublesEventMeta(eventKey: string, fallbackLabel: string): DoublesEventMeta {
  return (
    DOUBLES_EVENT_META[eventKey] ?? {
      label: fallbackLabel,
      kindLabel: "Doubles",
      accent: "#334155",
      headerBg: "#F8FAFC",
      border: "#CBD5E1",
      pillBg: "#E2E8F0",
      pillFg: "#1E293B",
    }
  );
}

function decodeCsvBytes(buf: ArrayBuffer): string {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(buf);
  } catch {
    return new TextDecoder("windows-1252").decode(buf);
  }
}

function confidenceBadgeStyle(confidence: string): {
  label: string;
  bg: string;
  fg: string;
} {
  switch (confidence) {
    case "mutual":
      return { label: "Mutual", bg: "#DCFCE7", fg: "#166534" };
    case "one_way":
      return { label: "One-way", bg: "#DBEAFE", fg: "#1E40AF" };
    case "conflict":
      return { label: "Review", bg: "#FEF3C7", fg: "#92400E" };
    default:
      return { label: "Manual", bg: "#E2E8F0", fg: "#1E293B" };
  }
}

function unpairedStatusMeta(status: string): {
  label: string;
  bg: string;
  fg: string;
} {
  switch (status) {
    case "seeking_partner":
      return { label: "Seeking Partner", bg: "#DBEAFE", fg: "#1E40AF" };
    case "confirm_pair":
      return { label: "Confirm Above", bg: "#FEF3C7", fg: "#92400E" };
    case "partner_in_other_event":
      return { label: "Other Event", bg: "#FEF3C7", fg: "#92400E" };
    case "partner_not_entered":
      return { label: "Not Entered", bg: "#FEE2E2", fg: "#991B1B" };
    case "partner_already_paired":
      return { label: "Already Paired", bg: "#FEF3C7", fg: "#92400E" };
    case "ambiguous":
      return { label: "Ambiguous", bg: "#FEF3C7", fg: "#92400E" };
    case "unchecked":
      return { label: "Unpaired", bg: "#E2E8F0", fg: "#334155" };
    default:
      return { label: "No Comment", bg: "#F1F5F9", fg: "#475569" };
  }
}

function genderChipMeta(gender: string): { label: string; bg: string; fg: string } {
  if (gender === "men") return { label: "M", bg: "#DBEAFE", fg: "#1E40AF" };
  if (gender === "women") return { label: "W", bg: "#FCE7F3", fg: "#9D174D" };
  return { label: "?", bg: "#FEF3C7", fg: "#92400E" };
}

function DoublesCommentPairingsReview({
  pairings,
  previewRows,
  rowSelections,
  personGenders,
  skippedRows,
  acceptedPairIds,
  manualPreviewPairs,
  onToggleAcceptedPair,
  onAddManualPair,
  onRemoveManualPair,
}: {
  pairings: OrganiserCsvDoublesEventPairingOut[];
  previewRows: OrganiserCsvRowPreviewOut[];
  rowSelections: Record<string, ResolvedMemberChoice>;
  personGenders: Record<string, string>;
  skippedRows: Record<number, boolean>;
  acceptedPairIds: Record<string, boolean>;
  manualPreviewPairs: Record<string, ManualPreviewPair[]>;
  onToggleAcceptedPair: (pairId: string, accepted: boolean) => void;
  onAddManualPair: (evKey: string, rowIndexA: number, rowIndexB: number) => void;
  onRemoveManualPair: (evKey: string, pairId: string) => void;
}) {
  const [activeEventFilter, setActiveEventFilter] = useState<string>("all");

  useEffect(() => {
    setActiveEventFilter("all");
  }, [pairings]);

  useEffect(() => {
    if (
      activeEventFilter !== "all" &&
      !pairings.some((p) => p.event_key === activeEventFilter)
    ) {
      setActiveEventFilter("all");
    }
  }, [activeEventFilter, pairings]);

  const rowByIdx = useMemo(
    () => new Map(previewRows.map((r) => [r.row_index, r])),
    [previewRows]
  );

  const displayNameForRow = (rowIndex: number, fallback: string) => {
    const r = rowByIdx.get(rowIndex);
    if (!r) return fallback;
    const gKey = r.person_key || `row:${r.row_index}`;
    return (
      rowSelections[gKey]?.label ||
      r.members[0]?.matched_display_name ||
      r.raw_display ||
      fallback
    );
  };

  const genderForRow = (rowIndex: number): string => {
    const r = rowByIdx.get(rowIndex);
    if (!r) return "";
    const gKey = r.person_key || `row:${r.row_index}`;
    return personGenders[gKey] || r.inferred_gender || "";
  };

  const eventCards = useMemo(() => {
    return pairings.map((ev) => {
      const evMeta = getDoublesEventMeta(ev.event_key, ev.event_label);
      const manualList = manualPreviewPairs[ev.event_key] ?? [];
      const manualConsumed = new Set<number>();
      const activeManualPairs: ManualPreviewPair[] = [];
      for (const mp of manualList) {
        if (
          skippedRows[mp.rowIndexA] ||
          skippedRows[mp.rowIndexB] ||
          manualConsumed.has(mp.rowIndexA) ||
          manualConsumed.has(mp.rowIndexB)
        ) {
          continue;
        }
        manualConsumed.add(mp.rowIndexA);
        manualConsumed.add(mp.rowIndexB);
        activeManualPairs.push(mp);
      }

      const activeAutoConsumed = new Set<number>();
      let readyPairsCount = activeManualPairs.length;
      let conflictReviewCount = 0;

      for (const sp of ev.suggested_pairs) {
        const isSkipped =
          Boolean(skippedRows[sp.row_index_a]) ||
          Boolean(skippedRows[sp.row_index_b]);
        const conflictsWithManual =
          manualConsumed.has(sp.row_index_a) ||
          manualConsumed.has(sp.row_index_b);
        const accepted =
          !isSkipped &&
          !conflictsWithManual &&
          Boolean(acceptedPairIds[sp.pair_id]);
        if (accepted) {
          readyPairsCount += 1;
          activeAutoConsumed.add(sp.row_index_a);
          activeAutoConsumed.add(sp.row_index_b);
        } else if (
          sp.confidence === "conflict" &&
          !isSkipped &&
          !conflictsWithManual
        ) {
          conflictReviewCount += 1;
        }
      }

      const allConsumed = new Set<number>([
        ...activeAutoConsumed,
        ...manualConsumed,
      ]);

      const remainingUnpaired: Array<{
        row_index: number;
        name: string;
        comment: string;
        status: string;
        reason: string;
      }> = [];
      const seenUnpairedIdx = new Set<number>();

      for (const sp of ev.suggested_pairs) {
        for (const [idx, nm, cmt, otherIdx, otherFallback] of [
          [
            sp.row_index_a,
            sp.name_a,
            sp.comment_a,
            sp.row_index_b,
            sp.name_b,
          ] as const,
          [
            sp.row_index_b,
            sp.name_b,
            sp.comment_b,
            sp.row_index_a,
            sp.name_a,
          ] as const,
        ]) {
          if (
            !skippedRows[idx] &&
            !allConsumed.has(idx) &&
            !seenUnpairedIdx.has(idx)
          ) {
            seenUnpairedIdx.add(idx);
            const otherName = displayNameForRow(otherIdx, otherFallback);
            remainingUnpaired.push({
              row_index: idx,
              name: displayNameForRow(idx, nm),
              comment: cmt,
              status:
                sp.confidence === "conflict" ? "confirm_pair" : "unchecked",
              reason:
                sp.confidence === "conflict"
                  ? `Suggested with ${otherName} in ${ev.event_label} — tick Pair above to confirm, or pick another partner here`
                  : `Unpaired from ${ev.event_label} suggestion — pair manually here or import solo`,
            });
          }
        }
      }

      for (const u of ev.unpaired) {
        if (
          !skippedRows[u.row_index] &&
          !allConsumed.has(u.row_index) &&
          !seenUnpairedIdx.has(u.row_index)
        ) {
          seenUnpairedIdx.add(u.row_index);
          remainingUnpaired.push({
            ...u,
            name: displayNameForRow(u.row_index, u.name),
          });
        }
      }

      return {
        ev,
        evMeta,
        manualConsumed,
        activeManualPairs,
        readyPairsCount,
        conflictReviewCount,
        remainingUnpaired,
      };
    });
  }, [
    pairings,
    manualPreviewPairs,
    skippedRows,
    acceptedPairIds,
    rowByIdx,
    rowSelections,
  ]);

  const visibleCards =
    activeEventFilter === "all"
      ? eventCards
      : eventCards.filter((c) => c.ev.event_key === activeEventFilter);

  const totals = eventCards.reduce(
    (acc, c) => ({
      pairs: acc.pairs + c.readyPairsCount,
      review: acc.review + c.conflictReviewCount,
      solo: acc.solo + c.remainingUnpaired.length,
    }),
    { pairs: 0, review: 0, solo: 0 }
  );

  return (
    <View style={styles.pairingSection}>
      <View style={styles.pairingHeaderBlock}>
        <Text style={styles.pairingSectionTitle}>
          Doubles Partnerships by Event (Same-Sex &amp; Mixed)
        </Text>
        <Text style={styles.pairingSectionSub}>
          Each doubles draw is matched separately from CSV Comment &amp; Member
          ID. Men&apos;s and Women&apos;s Doubles are Same-Sex; Mixed Doubles
          is Man + Woman. Unpaired/seeking-partner players stay listed under the
          competition they entered so you can pair them here or import solo.
        </Text>
      </View>

      {/* Event Filter / Summary Pill Bar */}
      <View style={styles.eventFilterBar}>
        <Pressable
          onPress={() => setActiveEventFilter("all")}
          style={[
            styles.eventFilterPill,
            activeEventFilter === "all" && styles.eventFilterPillAllActive,
          ]}
        >
          <Text
            style={[
              styles.eventFilterTitle,
              activeEventFilter === "all" && styles.eventFilterTitleAllActive,
            ]}
          >
            All Doubles ({pairings.length})
          </Text>
          <Text
            style={[
              styles.eventFilterSub,
              activeEventFilter === "all" && styles.eventFilterSubAllActive,
            ]}
          >
            {totals.pairs} pairs · {totals.review} review · {totals.solo} solo
          </Text>
        </Pressable>

        {eventCards.map(({ ev, evMeta, readyPairsCount, conflictReviewCount, remainingUnpaired }) => {
          const active = activeEventFilter === ev.event_key;
          return (
            <Pressable
              key={ev.event_key}
              onPress={() => setActiveEventFilter(ev.event_key)}
              style={[
                styles.eventFilterPill,
                {
                  borderColor: active ? evMeta.accent : evMeta.border,
                  backgroundColor: active ? evMeta.headerBg : colors.surface,
                  borderLeftWidth: 3,
                  borderLeftColor: evMeta.accent,
                },
              ]}
            >
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                <Text
                  style={[
                    styles.eventFilterTitle,
                    { color: active ? evMeta.pillFg : colors.text },
                  ]}
                >
                  {ev.event_label}
                </Text>
                <View
                  style={[
                    styles.kindMiniChip,
                    { backgroundColor: evMeta.pillBg },
                  ]}
                >
                  <Text
                    style={[styles.kindMiniChipText, { color: evMeta.pillFg }]}
                  >
                    {evMeta.kindLabel}
                  </Text>
                </View>
              </View>
              <Text style={styles.eventFilterSub}>
                {readyPairsCount} pairs
                {conflictReviewCount > 0 ? ` · ${conflictReviewCount} review` : ""}
                {` · ${remainingUnpaired.length} solo`}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {visibleCards.map(
        ({
          ev,
          evMeta,
          manualConsumed,
          activeManualPairs,
          readyPairsCount,
          conflictReviewCount,
          remainingUnpaired,
        }) => {
          const pairRowsCount =
            ev.suggested_pairs.length + activeManualPairs.length;

          return (
            <View
              key={ev.event_key}
              style={[
                styles.pairingEventCard,
                {
                  borderColor: evMeta.border,
                  borderLeftWidth: 4,
                  borderLeftColor: evMeta.accent,
                },
              ]}
            >
              <View
                style={[
                  styles.pairingEventHeader,
                  {
                    backgroundColor: evMeta.headerBg,
                    borderColor: evMeta.border,
                  },
                ]}
              >
                <View
                  style={{
                    flexDirection: "row",
                    flexWrap: "wrap",
                    alignItems: "center",
                    gap: 8,
                  }}
                >
                  <Text
                    style={[styles.pairingEventTitle, { color: evMeta.pillFg }]}
                  >
                    {ev.event_label}
                  </Text>
                  <View
                    style={[
                      styles.kindBadgePill,
                      {
                        backgroundColor: evMeta.pillBg,
                        borderColor: evMeta.border,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        styles.kindBadgePillText,
                        { color: evMeta.pillFg },
                      ]}
                    >
                      {evMeta.kindLabel}
                    </Text>
                  </View>
                </View>
                <View style={styles.kpiRow}>
                  <Badge
                    label={`${readyPairsCount} Pair${
                      readyPairsCount === 1 ? "" : "s"
                    } Ready`}
                    variant={readyPairsCount > 0 ? "green" : "neutral"}
                  />
                  {conflictReviewCount > 0 ? (
                    <Badge
                      label={`${conflictReviewCount} Review`}
                      variant="amber"
                    />
                  ) : null}
                  <Badge
                    label={`${remainingUnpaired.length} Solo in ${ev.event_label}`}
                    variant={remainingUnpaired.length > 0 ? "blue" : "neutral"}
                  />
                </View>
              </View>

              {pairRowsCount > 0 && Platform.OS === "web" ? (
                <div
                  style={{
                    overflowX: "auto",
                    width: "100%",
                    border: "1px solid #E2E8F0",
                    borderRadius: 6,
                  }}
                >
                  <table style={importTableStyle}>
                    <thead>
                      <tr
                        style={{
                          backgroundColor: "#F1F5F9",
                          borderBottom: "2px solid #CBD5E1",
                        }}
                      >
                        <th
                          style={{
                            ...importThStyle,
                            width: 48,
                            textAlign: "center",
                          }}
                        >
                          Pair
                        </th>
                        <th style={importThStyle}>Player 1</th>
                        <th style={importThStyle}>Player 2</th>
                        <th style={{ ...importThStyle, width: 92 }}>Match</th>
                        <th style={importThStyle}>Details</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ev.suggested_pairs.map((sp, sIdx) => {
                        const isSkipped =
                          Boolean(skippedRows[sp.row_index_a]) ||
                          Boolean(skippedRows[sp.row_index_b]);
                        const conflictsManual =
                          manualConsumed.has(sp.row_index_a) ||
                          manualConsumed.has(sp.row_index_b);
                        const checked =
                          !isSkipped &&
                          !conflictsManual &&
                          Boolean(acceptedPairIds[sp.pair_id]);
                        const badge = isSkipped
                          ? { label: "Skipped", bg: "#F1F5F9", fg: "#64748B" }
                          : conflictsManual
                          ? { label: "Manual", bg: "#E2E8F0", fg: "#475569" }
                          : confidenceBadgeStyle(sp.confidence);
                        return (
                          <tr
                            key={sp.pair_id}
                            style={{
                              backgroundColor:
                                sIdx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                              borderBottom: "1px solid #E2E8F0",
                              opacity: isSkipped || conflictsManual ? 0.5 : 1,
                            }}
                          >
                            <td style={{ ...importTdStyle, textAlign: "center" }}>
                              <input
                                type="checkbox"
                                checked={checked}
                                disabled={isSkipped || conflictsManual}
                                onChange={(e) =>
                                  onToggleAcceptedPair(
                                    sp.pair_id,
                                    e.target.checked
                                  )
                                }
                              />
                            </td>
                            <td style={importTdStyle}>
                              <div style={{ fontWeight: 700, color: "#0F172A" }}>
                                {displayNameForRow(sp.row_index_a, sp.name_a)}
                              </div>
                              {sp.comment_a ? (
                                <div style={{ fontSize: 11, color: "#64748B" }}>
                                  “{sp.comment_a}”
                                </div>
                              ) : null}
                            </td>
                            <td style={importTdStyle}>
                              <div style={{ fontWeight: 700, color: "#0F172A" }}>
                                {displayNameForRow(sp.row_index_b, sp.name_b)}
                              </div>
                              {sp.comment_b ? (
                                <div style={{ fontSize: 11, color: "#64748B" }}>
                                  “{sp.comment_b}”
                                </div>
                              ) : null}
                            </td>
                            <td style={importTdStyle}>
                              <span
                                style={{
                                  display: "inline-block",
                                  padding: "2px 7px",
                                  borderRadius: 4,
                                  fontSize: 11,
                                  fontWeight: 800,
                                  backgroundColor: badge.bg,
                                  color: badge.fg,
                                  whiteSpace: "nowrap",
                                }}
                              >
                                {badge.label}
                              </span>
                            </td>
                            <td
                              style={{
                                ...importTdStyle,
                                fontSize: 11,
                                color: "#475569",
                              }}
                            >
                              {sp.reason}
                            </td>
                          </tr>
                        );
                      })}

                      {activeManualPairs.map((mp, mIdx) => {
                        const rA = rowByIdx.get(mp.rowIndexA);
                        const rB = rowByIdx.get(mp.rowIndexB);
                        const badge = confidenceBadgeStyle("manual");
                        return (
                          <tr
                            key={mp.id}
                            style={{
                              backgroundColor:
                                (ev.suggested_pairs.length + mIdx) % 2 === 1
                                  ? "#F8FAFC"
                                  : "#FFFFFF",
                              borderBottom: "1px solid #E2E8F0",
                            }}
                          >
                            <td style={{ ...importTdStyle, textAlign: "center" }}>
                              <button
                                type="button"
                                onClick={() =>
                                  onRemoveManualPair(ev.event_key, mp.id)
                                }
                                style={tinyLinkBtnStyle}
                              >
                                Unpair
                              </button>
                            </td>
                            <td style={importTdStyle}>
                              <div style={{ fontWeight: 700, color: "#0F172A" }}>
                                {displayNameForRow(
                                  mp.rowIndexA,
                                  rA?.raw_display ?? `#${mp.rowIndexA}`
                                )}
                              </div>
                              {rA?.notes ? (
                                <div style={{ fontSize: 11, color: "#64748B" }}>
                                  “{rA.notes}”
                                </div>
                              ) : null}
                            </td>
                            <td style={importTdStyle}>
                              <div style={{ fontWeight: 700, color: "#0F172A" }}>
                                {displayNameForRow(
                                  mp.rowIndexB,
                                  rB?.raw_display ?? `#${mp.rowIndexB}`
                                )}
                              </div>
                              {rB?.notes ? (
                                <div style={{ fontSize: 11, color: "#64748B" }}>
                                  “{rB.notes}”
                                </div>
                              ) : null}
                            </td>
                            <td style={importTdStyle}>
                              <span
                                style={{
                                  display: "inline-block",
                                  padding: "2px 7px",
                                  borderRadius: 4,
                                  fontSize: 11,
                                  fontWeight: 800,
                                  backgroundColor: badge.bg,
                                  color: badge.fg,
                                  whiteSpace: "nowrap",
                                }}
                              >
                                {badge.label}
                              </span>
                            </td>
                            <td
                              style={{
                                ...importTdStyle,
                                fontSize: 11,
                                color: "#475569",
                              }}
                            >
                              Paired manually in {ev.event_label} preview
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : null}

              {remainingUnpaired.length > 0 && Platform.OS === "web" ? (
                <View style={styles.unpairedBox}>
                  <View
                    style={[
                      styles.unpairedHeaderBar,
                      {
                        backgroundColor: evMeta.headerBg,
                        borderColor: evMeta.border,
                      },
                    ]}
                  >
                    <View
                      style={{
                        flexDirection: "row",
                        flexWrap: "wrap",
                        alignItems: "center",
                        gap: 8,
                      }}
                    >
                      <View
                        style={[
                          styles.kindBadgePill,
                          {
                            backgroundColor: evMeta.pillBg,
                            borderColor: evMeta.border,
                          },
                        ]}
                      >
                        <Text
                          style={[
                            styles.kindBadgePillText,
                            { color: evMeta.pillFg },
                          ]}
                        >
                          {ev.event_label}
                        </Text>
                      </View>
                      <Text style={styles.unpairedBoxTitle}>
                        Unpaired / Seeking Partner in {ev.event_label} (
                        {remainingUnpaired.length})
                      </Text>
                    </View>
                    <Text style={styles.unpairedBoxSub}>
                      {evMeta.kindLabel} · Pair two players below for{" "}
                      {ev.event_label}, or import as solo entrants to partner up
                      later in Draw Builder.
                    </Text>
                  </View>

                  <div
                    style={{
                      overflowX: "auto",
                      width: "100%",
                      border: `1px solid ${evMeta.border}`,
                      borderRadius: 6,
                    }}
                  >
                    <table style={importTableStyle}>
                      <thead>
                        <tr
                          style={{
                            backgroundColor: "#F8FAFC",
                            borderBottom: "1px solid #CBD5E1",
                          }}
                        >
                          <th style={importThStyle}>Player</th>
                          <th style={{ ...importThStyle, width: 132 }}>
                            Competition
                          </th>
                          <th style={importThStyle}>Comment</th>
                          <th style={{ ...importThStyle, width: 122 }}>
                            Status
                          </th>
                          <th style={importThStyle}>Reason</th>
                          <th style={{ ...importThStyle, width: 205 }}>
                            Pair Manually
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {remainingUnpaired.map((u, idx) => {
                          const meta = unpairedStatusMeta(u.status);
                          const isMixed = ev.event_key === "mixed_doubles";
                          const uGender = genderForRow(u.row_index);
                          const uChip = genderChipMeta(uGender);
                          const rawOthers = remainingUnpaired.filter(
                            (o) => o.row_index !== u.row_index
                          );
                          const others = isMixed
                            ? [...rawOthers].sort((a, b) => {
                                const ga = genderForRow(a.row_index);
                                const gb = genderForRow(b.row_index);
                                const rank = (g: string) => {
                                  if (uGender && g && g !== uGender) return 0;
                                  if (!g || !uGender) return 1;
                                  return 2;
                                };
                                return rank(ga) - rank(gb);
                              })
                            : rawOthers;
                          return (
                            <tr
                              key={u.row_index}
                              style={{
                                backgroundColor:
                                  idx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                                borderBottom: "1px solid #E2E8F0",
                              }}
                            >
                              <td
                                style={{
                                  ...importTdStyle,
                                  fontWeight: 700,
                                  color: "#0F172A",
                                }}
                              >
                                <div
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    flexWrap: "wrap",
                                  }}
                                >
                                  <span>{u.name}</span>
                                  {isMixed ? (
                                    <span
                                      style={{
                                        display: "inline-block",
                                        padding: "1px 5px",
                                        borderRadius: 4,
                                        fontSize: 10,
                                        fontWeight: 800,
                                        backgroundColor: uChip.bg,
                                        color: uChip.fg,
                                      }}
                                    >
                                      {uChip.label}
                                    </span>
                                  ) : null}
                                </div>
                              </td>
                              <td style={importTdStyle}>
                                <span
                                  style={{
                                    display: "inline-block",
                                    padding: "2px 7px",
                                    borderRadius: 4,
                                    fontSize: 11,
                                    fontWeight: 800,
                                    backgroundColor: evMeta.pillBg,
                                    color: evMeta.pillFg,
                                    whiteSpace: "nowrap",
                                  }}
                                >
                                  {ev.event_label}
                                </span>
                              </td>
                              <td
                                style={{
                                  ...importTdStyle,
                                  fontSize: 11,
                                  color: "#475569",
                                }}
                              >
                                {u.comment || "—"}
                              </td>
                              <td style={importTdStyle}>
                                <span
                                  style={{
                                    display: "inline-block",
                                    padding: "2px 7px",
                                    borderRadius: 4,
                                    fontSize: 11,
                                    fontWeight: 800,
                                    backgroundColor: meta.bg,
                                    color: meta.fg,
                                    whiteSpace: "nowrap",
                                  }}
                                >
                                  {meta.label}
                                </span>
                              </td>
                              <td
                                style={{
                                  ...importTdStyle,
                                  fontSize: 11,
                                  color: "#475569",
                                }}
                              >
                                {u.reason}
                              </td>
                              <td style={importTdStyle}>
                                {others.length > 0 ? (
                                  <select
                                    value=""
                                    onChange={(e) => {
                                      const val = Number(e.target.value);
                                      if (val) {
                                        onAddManualPair(
                                          ev.event_key,
                                          u.row_index,
                                          val
                                        );
                                      }
                                    }}
                                    style={{
                                      boxSizing: "border-box",
                                      width: "100%",
                                      fontSize: 11,
                                      fontWeight: 700,
                                      padding: "3px 5px",
                                      borderRadius: 4,
                                      border: "1px solid #CBD5E1",
                                      backgroundColor: "#FFFFFF",
                                      color: "#0F172A",
                                    }}
                                  >
                                    <option value="">
                                      {`Pair in ${ev.event_label}…`}
                                    </option>
                                    {others.map((o) => {
                                      const og = isMixed
                                        ? genderForRow(o.row_index)
                                        : "";
                                      const ogSuffix = isMixed
                                        ? og === "men"
                                          ? " (M)"
                                          : og === "women"
                                          ? " (W)"
                                          : " (?)"
                                        : "";
                                      return (
                                        <option
                                          key={o.row_index}
                                          value={String(o.row_index)}
                                        >
                                          {o.name}
                                          {ogSuffix}
                                        </option>
                                      );
                                    })}
                                  </select>
                                ) : (
                                  <span
                                    style={{ fontSize: 11, color: "#94A3B8" }}
                                  >
                                    Import solo
                                  </span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </View>
              ) : null}
            </View>
          );
        }
      )}
    </View>
  );
}

export function EntriesImportPanel({
  competitionSlug = "brookside",
  competitionName = "Brookside",
  hasHandicap = true,
  theme = BROOKSIDE_THEME,
  year,
  draws,
  onWorkspaceChanged,
}: {
  competitionSlug?: string;
  competitionName?: string;
  hasHandicap?: boolean;
  theme?: CompetitionTheme;
  year: number;
  draws: OrganiserDrawMetaOut[];
  onWorkspaceChanged: () => void;
}) {
  const [mode, setMode] = useState<"csv" | "late" | "entrants">("csv");
  const [notice, setNotice] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  // CSV Import state
  const [csvEventKey, setCsvEventKey] = useState<string>("auto");
  const [csvText, setCsvText] = useState("");
  const [loadedFiles, setLoadedFiles] = useState<string[]>([]);
  const [autoAssignRatings, setAutoAssignRatings] = useState<boolean>(true);
  const [mapping, setMapping] = useState<OrganiserCsvMappingIn | null>(null);
  const [preview, setPreview] = useState<OrganiserCsvPreviewOut | null>(null);
  const [rowSelections, setRowSelections] = useState<
    Record<string, ResolvedMemberChoice>
  >({});
  const [personGenders, setPersonGenders] = useState<Record<string, string>>({});
  const [skippedRows, setSkippedRows] = useState<Record<number, boolean>>({});
  const [acceptedPairIds, setAcceptedPairIds] = useState<Record<string, boolean>>({});
  const [manualPreviewPairs, setManualPreviewPairs] = useState<
    Record<string, Array<{ id: string; rowIndexA: number; rowIndexB: number }>>
  >({});
  const [pickerTarget, setPickerTarget] = useState<{
    selKey: string;
    groupKey: string;
    rawName: string;
  } | null>(null);

  // Late entry state
  const [lateEventKey, setLateEventKey] = useState<string>("mens_singles");
  const [lateGrade, setLateGrade] = useState<string>("TBC");
  const [lateReason, setLateReason] = useState<string>("");
  const [lateSlot1, setLateSlot1] = useState<{
    competitor_id?: number | null;
    ladder_player_id?: number | null;
    label: string;
    newFirst?: string;
    newLast?: string;
    newGender?: string;
  } | null>(null);
  const [lateSlot2, setLateSlot2] = useState<{
    competitor_id?: number | null;
    ladder_player_id?: number | null;
    label: string;
    newFirst?: string;
    newLast?: string;
    newGender?: string;
  } | null>(null);
  const [latePickerSlot, setLatePickerSlot] = useState<1 | 2 | null>(null);

  // Shared modal person search
  const [searchQuery, setSearchQuery] = useState("");
  const [newFirst, setNewFirst] = useState("");
  const [newLast, setNewLast] = useState("");
  const [newGender, setNewGender] = useState("");

  // Manage draw entrants state
  const [manageDrawSlug, setManageDrawSlug] = useState<string>(
    draws[0]?.slug ?? ""
  );
  const [swapTarget, setSwapTarget] = useState<{
    entrant: OrganiserDrawEntrantOptionOut;
    slot: number;
  } | null>(null);

  useEffect(() => {
    setPreview(null);
    setMapping(null);
    setRowSelections({});
    setPersonGenders({});
    setSkippedRows({});
    setAcceptedPairIds({});
    setManualPreviewPairs({});
    if (draws.length > 0 && !draws.some((d) => d.slug === manageDrawSlug)) {
      setManageDrawSlug(draws[0].slug);
    }
  }, [year, draws, manageDrawSlug]);

  const personGroups = useMemo(() => {
    if (!preview) return [];
    const groups: {
      groupKey: string;
      isPairRow: boolean;
      rawDisplay: string;
      email: string;
      rows: OrganiserCsvRowPreviewOut[];
      primaryMember: OrganiserCsvMemberPreviewOut | null;
      autoGrade: string;
      autoGradeSource: string;
      parsedTeam: number | null;
      inferredGender: string;
    }[] = [];
    const byKey = new Map<string, (typeof groups)[number]>();

    for (const row of preview.rows) {
      const isPair = row.members.length > 1;
      const gKey = isPair
        ? `pair:${row.row_index}`
        : row.person_key || `row:${row.row_index}`;
      let grp = byKey.get(gKey);
      if (!grp) {
        const m0 = row.members[0] ?? null;
        grp = {
          groupKey: gKey,
          isPairRow: isPair,
          rawDisplay: row.raw_display,
          email: m0?.email ?? "",
          rows: [],
          primaryMember: m0,
          autoGrade: row.auto_grade ?? "",
          autoGradeSource: row.auto_grade_source ?? "",
          parsedTeam: row.parsed_team ?? null,
          inferredGender: row.inferred_gender ?? "",
        };
        byKey.set(gKey, grp);
        groups.push(grp);
      }
      grp.rows.push(row);
      if (!grp.inferredGender && row.inferred_gender) {
        grp.inferredGender = row.inferred_gender;
      }
      if (
        row.auto_grade &&
        row.auto_grade !== "TBC" &&
        (!grp.autoGrade || grp.autoGrade === "TBC")
      ) {
        grp.autoGrade = row.auto_grade;
        grp.autoGradeSource = row.auto_grade_source ?? "";
      } else if (!grp.autoGradeSource && row.auto_grade_source) {
        grp.autoGrade = row.auto_grade ?? "";
        grp.autoGradeSource = row.auto_grade_source;
      }
      if (grp.parsedTeam === null && row.parsed_team !== null && row.parsed_team !== undefined) {
        grp.parsedTeam = row.parsed_team;
      }
    }
    return groups;
  }, [preview]);

  const peopleSearchQuery = useQuery({
    queryKey: ["organiser-people-search-entries", searchQuery.trim()],
    enabled: Boolean(
      (pickerTarget || latePickerSlot || swapTarget) &&
        searchQuery.trim().length >= 2
    ),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/people/search/",
        {
          params: { query: { q: searchQuery.trim(), limit: 15 } },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Search failed."));
      }
      return data.options;
    },
  });

  const drawEntrantsQuery = useQuery({
    queryKey: [
      "organiser-draw-entrants-manage",
      competitionSlug,
      year,
      manageDrawSlug,
    ],
    enabled: Boolean(mode === "entrants" && manageDrawSlug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/matches/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: manageDrawSlug,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not load draw entrants."));
      }
      return data;
    },
  });

  const csvPreviewMutation = useMutation({
    mutationFn: async (overrideMapping: OrganiserCsvMappingIn | null) => {
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/entries/csv-preview/",
        {
          params: { path: { competition_slug: competitionSlug, year } },
          body: {
            event_key: csvEventKey,
            csv_text: csvText,
            mapping: overrideMapping,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not parse CSV."));
      }
      return data;
    },
    onSuccess: (data) => {
      setPreview(data);
      setMapping(data.detected_mapping as OrganiserCsvMappingIn);
      const initialSelections: Record<string, ResolvedMemberChoice> = {};
      const initialGenders: Record<string, string> = {};
      const initialSkipped: Record<number, boolean> = {};
      for (const row of data.rows) {
        if (row.already_in_draw) {
          initialSkipped[row.row_index] = true;
        }
        const isPair = row.members.length > 1;
        const gKey = isPair
          ? `pair:${row.row_index}`
          : row.person_key || `row:${row.row_index}`;
        if (!isPair && row.inferred_gender && !initialGenders[gKey]) {
          initialGenders[gKey] = row.inferred_gender;
        }
        row.members.forEach((m, mIdx) => {
          const selKey = isPair ? `${row.row_index}:${mIdx}` : gKey;
          if (m.status === "matched" && !initialSelections[selKey]) {
            initialSelections[selKey] = {
              competitor_id: m.competitor_id ?? null,
              ladder_player_id: m.ladder_player_id ?? null,
              raw_name: m.raw_name,
              label: m.matched_display_name || m.raw_name,
            };
          }
        });
      }
      const initialPairAccepted: Record<string, boolean> = {};
      for (const evP of data.doubles_pairings ?? []) {
        for (const sp of evP.suggested_pairs) {
          initialPairAccepted[sp.pair_id] = Boolean(sp.default_accepted);
        }
      }
      setRowSelections(initialSelections);
      setPersonGenders(initialGenders);
      setSkippedRows(initialSkipped);
      setAcceptedPairIds(initialPairAccepted);
      setManualPreviewPairs({});
      setNotice(null);
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const csvCommitMutation = useMutation({
    mutationFn: async () => {
      if (!preview) throw new Error("Run preview first.");

      const buildCommitMember = (
        row: OrganiserCsvRowPreviewOut,
        m: OrganiserCsvMemberPreviewOut,
        mIdx: number
      ) => {
        const isPair = row.members.length > 1;
        const gKey = isPair
          ? `pair:${row.row_index}`
          : row.person_key || `row:${row.row_index}`;
        const genderVal =
          (!isPair ? personGenders[gKey] : "") || row.inferred_gender || "";
        const selKey = isPair ? `${row.row_index}:${mIdx}` : gKey;
        const sel = rowSelections[selKey];
        if (sel) {
          return {
            competitor_id: sel.competitor_id,
            ladder_player_id: sel.ladder_player_id,
            raw_name: sel.raw_name,
            gender: genderVal,
          };
        }
        return {
          competitor_id: m.competitor_id ?? null,
          ladder_player_id: m.ladder_player_id ?? null,
          raw_name: m.raw_name,
          gender: genderVal,
        };
      };

      const consumedRowIndices = new Set<number>();
      const combinedPairRows: OrganiserCsvRowCommitIn[] = [];

      if (!hasHandicap && preview.doubles_pairings?.length) {
        const rowByIdx = new Map<number, OrganiserCsvRowPreviewOut>(
          preview.rows.map((r) => [r.row_index, r])
        );
        const tryMergePair = (idxA: number, idxB: number, evKey: string) => {
          if (consumedRowIndices.has(idxA) || consumedRowIndices.has(idxB)) {
            return;
          }
          if (skippedRows[idxA] || skippedRows[idxB]) {
            return;
          }
          const rA = rowByIdx.get(idxA);
          const rB = rowByIdx.get(idxB);
          if (!rA || !rB || rA.members.length !== 1 || rB.members.length !== 1) {
            return;
          }
          consumedRowIndices.add(idxA);
          consumedRowIndices.add(idxB);
          combinedPairRows.push({
            event_key: evKey || rA.event_key || preview.event_key,
            members: [
              buildCommitMember(rA, rA.members[0], 0),
              buildCommitMember(rB, rB.members[0], 0),
            ],
            parsed_team: null,
            grade: "",
            notes: [rA.notes, rB.notes].filter(Boolean).join(" | "),
            skip: false,
          });
        };

        for (const evP of preview.doubles_pairings) {
          for (const sp of evP.suggested_pairs) {
            if (acceptedPairIds[sp.pair_id]) {
              tryMergePair(sp.row_index_a, sp.row_index_b, evP.event_key);
            }
          }
          for (const mp of manualPreviewPairs[evP.event_key] ?? []) {
            tryMergePair(mp.rowIndexA, mp.rowIndexB, evP.event_key);
          }
        }
      }

      const commitRows: OrganiserCsvRowCommitIn[] = [
        ...combinedPairRows,
        ...preview.rows
          .filter((row) => !consumedRowIndices.has(row.row_index))
          .map((row) => ({
            event_key: row.event_key || preview.event_key,
            members: row.members.map((m, mIdx) =>
              buildCommitMember(row, m, mIdx)
            ),
            parsed_team: row.parsed_team ?? null,
            grade: row.parsed_grade || "",
            notes: row.notes || "",
            skip: Boolean(skippedRows[row.row_index]),
          })),
      ];

      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/entries/csv-commit/",
        {
          params: { path: { competition_slug: competitionSlug, year } },
          body: {
            event_key: preview.event_key,
            rows: commitRows,
            create_draw_if_missing: true,
            auto_assign_ratings: hasHandicap ? autoAssignRatings : false,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not commit CSV entries."));
      }
      return data;
    },
    onSuccess: (res) => {
      setPreview(null);
      setAcceptedPairIds({});
      setManualPreviewPairs({});
      const drawsLbl =
        res.draws_touched && res.draws_touched.length > 0
          ? res.draws_touched.join(", ")
          : res.draw_slug;
      const msg = hasHandicap
        ? `Imported ${res.entrants_created} entrant(s) into ${drawsLbl} (${res.competitors_created} new player(s), ${res.ratings_created} rating(s) created, ${res.ratings_auto_assigned ?? 0} auto-rated from prior/engine, ${res.entrants_skipped_duplicate} duplicate(s) skipped).`
        : `Imported ${res.entrants_created} entrant(s) into ${drawsLbl} (${res.competitors_created} new player(s), ${res.entrants_skipped_duplicate} duplicate(s) skipped).`;
      setNotice({
        type: "ok",
        text: msg,
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const lateEntryMutation = useMutation({
    mutationFn: async () => {
      const ev = EVENTS.find((e) => e.key === lateEventKey) ?? EVENTS[0];
      const compIds: number[] = [];
      const lpIds: number[] = [];
      const newPlayers: { first_name: string; last_name: string; gender: string }[] = [];

      const slotsToSend = ev.isDoubles && lateSlot2 ? [lateSlot1, lateSlot2] : [lateSlot1];
      for (const slot of slotsToSend) {
        if (!slot) throw new Error("Select at least Player 1 first.");
        if (slot.competitor_id) compIds.push(slot.competitor_id);
        else if (slot.ladder_player_id) lpIds.push(slot.ladder_player_id);
        else if (slot.newFirst) {
          newPlayers.push({
            first_name: slot.newFirst,
            last_name: slot.newLast || "",
            gender: slot.newGender || "",
          });
        }
      }

      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/entries/",
        {
          params: { path: { competition_slug: competitionSlug, year } },
          body: {
            category: ev.category,
            is_doubles: ev.isDoubles,
            add_to_draw: true,
            competitor_ids: compIds,
            ladder_player_ids: lpIds,
            new_players: newPlayers,
            grade: hasHandicap ? lateGrade : "",
            override_reason: lateReason,
            notes: "",
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not add late entry."));
      }
      return data;
    },
    onSuccess: (res) => {
      setLateSlot1(null);
      setLateSlot2(null);
      setLateReason("");
      setNotice({
        type: "ok",
        text: `Added ${res.display_label}${
          hasHandicap && res.grade ? ` (${res.grade})` : ""
        } to ${res.draw_slug ?? "edition"}.`,
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const swapMemberMutation = useMutation({
    mutationFn: async ({
      entrant,
      slot,
      choice,
    }: {
      entrant: OrganiserDrawEntrantOptionOut;
      slot: number;
      choice: {
        competitor_id?: number | null;
        ladder_player_id?: number | null;
        raw_name?: string;
      };
    }) => {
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
          params: { path: { entrant_id: entrant.id } },
          body: { members: merged, also_save_edition_rating: hasHandicap } as never,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not swap member."));
      }
      return data;
    },
    onSuccess: (res) => {
      setSwapTarget(null);
      setNotice({
        type: "ok",
        text: `Updated entrant: ${res.display_label}${
          hasHandicap ? ` (${res.effective_grade || "TBC"})` : ""
        }.`,
      });
      onWorkspaceChanged();
      void drawEntrantsQuery.refetch();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const deleteEntrantMutation = useMutation({
    mutationFn: async (entrantId: number) => {
      const { data, error } = await apiClient.DELETE(
        "/v1/competitions/organiser/entrants/{entrant_id}/",
        { params: { path: { entrant_id: entrantId } } }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not remove entrant."));
      }
      return data;
    },
    onSuccess: (res) => {
      setNotice({ type: "ok", text: `Removed ${res.display_label}.` });
      onWorkspaceChanged();
      void drawEntrantsQuery.refetch();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const withdrawEntrantMutation = useMutation({
    mutationFn: async (entrantId: number) => {
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/entrants/{entrant_id}/",
        {
          params: { path: { entrant_id: entrantId } },
          body: {
            clear_seed: false,
            also_save_edition_rating: hasHandicap,
            withdraw_mode: "bye_walkover",
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not withdraw entrant."));
      }
      return data;
    },
    onSuccess: (res) => {
      setNotice({
        type: "ok",
        text: `Withdrew ${res.display_label} (${res.walkovers_awarded} walkover(s) awarded).`,
      });
      onWorkspaceChanged();
      void drawEntrantsQuery.refetch();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const handleWebFileSelected = async (
    ev: React.ChangeEvent<HTMLInputElement>
  ) => {
    const fileList = ev.target.files;
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    try {
      const texts = await Promise.all(
        files.map(async (f) => {
          const buf = await f.arrayBuffer();
          return {
            name: f.name,
            text: decodeCsvBytes(buf).replace(/^\uFEFF/, ""),
          };
        })
      );
      const firstText = texts[0]?.text ?? "";
      const firstNl = firstText.indexOf("\n");
      const firstHeader = (firstNl >= 0 ? firstText.slice(0, firstNl) : firstText)
        .replace(/\r$/, "")
        .trim();

      const chunks: string[] = [firstText.trimEnd()];
      for (const item of texts.slice(1)) {
        const nl = item.text.indexOf("\n");
        const hdr = (nl >= 0 ? item.text.slice(0, nl) : item.text)
          .replace(/\r$/, "")
          .trim();
        const body =
          hdr && firstHeader && hdr === firstHeader && nl >= 0
            ? item.text.slice(nl + 1)
            : item.text;
        if (body.trim()) {
          chunks.push(body.trimEnd());
        }
      }
      setCsvText(chunks.join("\n"));
      setLoadedFiles(files.map((f) => f.name));
      setPreview(null);
      setNotice(null);
    } catch {
      setNotice({ type: "err", text: "Could not read selected CSV file(s)." });
    } finally {
      ev.target.value = "";
    }
  };

  const lateEvDef = EVENTS.find((e) => e.key === lateEventKey) ?? EVENTS[0];

  const { committedPairsCount, unpairedSolosTotal, unpairedSolosByEvent } =
    useMemo(() => {
      if (hasHandicap || !preview?.doubles_pairings?.length) {
        return {
          committedPairsCount: 0,
          unpairedSolosTotal: 0,
          unpairedSolosByEvent: [] as Array<{
            eventKey: string;
            eventLabel: string;
            count: number;
          }>,
        };
      }
      const consumed = new Set<number>();
      let cnt = 0;
      const soloList: Array<{
        eventKey: string;
        eventLabel: string;
        count: number;
      }> = [];
      let soloTotal = 0;

      for (const evP of preview.doubles_pairings) {
        const evConsumed = new Set<number>();
        for (const sp of evP.suggested_pairs) {
          if (
            acceptedPairIds[sp.pair_id] &&
            !skippedRows[sp.row_index_a] &&
            !skippedRows[sp.row_index_b] &&
            !consumed.has(sp.row_index_a) &&
            !consumed.has(sp.row_index_b)
          ) {
            consumed.add(sp.row_index_a);
            consumed.add(sp.row_index_b);
            evConsumed.add(sp.row_index_a);
            evConsumed.add(sp.row_index_b);
            cnt += 1;
          }
        }
        for (const mp of manualPreviewPairs[evP.event_key] ?? []) {
          if (
            !skippedRows[mp.rowIndexA] &&
            !skippedRows[mp.rowIndexB] &&
            !consumed.has(mp.rowIndexA) &&
            !consumed.has(mp.rowIndexB)
          ) {
            consumed.add(mp.rowIndexA);
            consumed.add(mp.rowIndexB);
            evConsumed.add(mp.rowIndexA);
            evConsumed.add(mp.rowIndexB);
            cnt += 1;
          }
        }
        const evSolos = preview.rows.filter(
          (r) =>
            r.event_key === evP.event_key &&
            !r.already_in_draw &&
            !skippedRows[r.row_index] &&
            r.members.length === 1 &&
            !evConsumed.has(r.row_index)
        ).length;
        if (evSolos > 0) {
          soloTotal += evSolos;
          soloList.push({
            eventKey: evP.event_key,
            eventLabel: evP.event_label,
            count: evSolos,
          });
        }
      }
      return {
        committedPairsCount: cnt,
        unpairedSolosTotal: soloTotal,
        unpairedSolosByEvent: soloList,
      };
    }, [hasHandicap, preview, acceptedPairIds, manualPreviewPairs, skippedRows]);

  const canCommitCsv =
    preview !== null &&
    preview.rows.some((row) => {
      if (skippedRows[row.row_index]) return false;
      const isPair = row.members.length > 1;
      const gKey = isPair
        ? `pair:${row.row_index}`
        : row.person_key || `row:${row.row_index}`;
      return row.members.every((_, idx) =>
        Boolean(rowSelections[isPair ? `${row.row_index}:${idx}` : gKey])
      );
    });

  const unresolvedCommitCount = preview
    ? preview.rows.filter((row) => {
        if (skippedRows[row.row_index]) return false;
        const isPair = row.members.length > 1;
        const gKey = isPair
          ? `pair:${row.row_index}`
          : row.person_key || `row:${row.row_index}`;
        return row.members.some(
          (_, idx) => !rowSelections[isPair ? `${row.row_index}:${idx}` : gKey]
        );
      }).length
    : 0;

  const matchedPeopleCount = personGroups.filter((grp) =>
    grp.isPairRow
      ? grp.rows[0].members.every((_, idx) =>
          Boolean(rowSelections[`${grp.rows[0].row_index}:${idx}`])
        )
      : Boolean(rowSelections[grp.groupKey])
  ).length;
  const needsReviewPeopleCount = personGroups.length - matchedPeopleCount;

  const handlePersonSelectedFromModal = (opt: OrganiserPeopleSearchOptionOut) => {
    if (pickerTarget) {
      setRowSelections((prev) => ({
        ...prev,
        [pickerTarget.selKey]: {
          competitor_id: opt.competitor_id ?? null,
          ladder_player_id: opt.ladder_player_id ?? null,
          raw_name: pickerTarget.rawName,
          label: opt.display_name,
        },
      }));
      if (opt.gender === "men" || opt.gender === "women") {
        setPersonGenders((prev) => ({ ...prev, [pickerTarget.groupKey]: opt.gender }));
      }
      setPickerTarget(null);
    } else if (latePickerSlot) {
      const val = {
        competitor_id: opt.competitor_id ?? null,
        ladder_player_id: opt.ladder_player_id ?? null,
        label: opt.display_name,
      };
      if (latePickerSlot === 1) setLateSlot1(val);
      else setLateSlot2(val);
      setLatePickerSlot(null);
    } else if (swapTarget) {
      swapMemberMutation.mutate({
        entrant: swapTarget.entrant,
        slot: swapTarget.slot,
        choice: {
          competitor_id: opt.competitor_id ?? null,
          ladder_player_id: opt.ladder_player_id ?? null,
          raw_name: opt.display_name,
        },
      });
    }
    setSearchQuery("");
    setNewFirst("");
    setNewLast("");
    setNewGender("");
  };

  const handleCreateNewFromModal = () => {
    const first = newFirst.trim();
    const last = newLast.trim();
    if (!first) return;
    const full = `${first} ${last}`.trim();
    if (pickerTarget) {
      setRowSelections((prev) => ({
        ...prev,
        [pickerTarget.selKey]: {
          competitor_id: null,
          ladder_player_id: null,
          raw_name: full,
          label: `${full} (New)`,
          create_new: true,
        },
      }));
      if (newGender) {
        setPersonGenders((prev) => ({ ...prev, [pickerTarget.groupKey]: newGender }));
      }
      setPickerTarget(null);
    } else if (latePickerSlot) {
      const val = {
        label: `${full} (New)`,
        newFirst: first,
        newLast: last,
        newGender: newGender || undefined,
      };
      if (latePickerSlot === 1) setLateSlot1(val);
      else setLateSlot2(val);
      setLatePickerSlot(null);
    } else if (swapTarget) {
      swapMemberMutation.mutate({
        entrant: swapTarget.entrant,
        slot: swapTarget.slot,
        choice: { raw_name: full },
      });
    }
    setSearchQuery("");
    setNewFirst("");
    setNewLast("");
    setNewGender("");
  };

  return (
    <View style={styles.container}>
      {notice ? (
        <Card
          style={[
            styles.noticeCard,
            notice.type === "err" ? styles.noticeErr : styles.noticeOk,
          ]}
        >
          <Text
            style={[
              styles.noticeText,
              {
                color:
                  notice.type === "err" ? colors.danger : colors.courtGreen,
              },
            ]}
          >
            {notice.text}
          </Text>
          <Pressable onPress={() => setNotice(null)} hitSlop={8}>
            <Ionicons name="close" size={16} color={colors.textMuted} />
          </Pressable>
        </Card>
      ) : null}

      <View style={styles.modeRow}>
        {(
          [
            { id: "csv", label: "ClubSolution CSV Import" },
            { id: "late", label: "+ Add Late Entry" },
            { id: "entrants", label: "Dropouts & Partner Swaps" },
          ] as const
        ).map((m) => {
          const active = mode === m.id;
          return (
            <Pressable
              key={m.id}
              onPress={() => setMode(m.id)}
              style={[
                styles.modeBtn,
                active && {
                  backgroundColor: theme.accent,
                  borderColor: theme.accent,
                },
              ]}
            >
              <Text
                style={[styles.modeBtnText, active && styles.modeBtnTextActive]}
              >
                {m.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {/* 1. CLUBSOLUTION CSV IMPORT */}
      {mode === "csv" ? (
        <Card style={styles.panelCard}>
          <Text style={styles.panelTitle}>
            Import ClubSolution Signups ({competitionName} {year})
          </Text>
          <Text style={styles.panelSub}>
            {hasHandicap
              ? 'Upload 1 combined CSV or select multiple per-event ClubSolution exports. Columns ("Titel", "Name", "Email", "Comment") are auto-detected, Doubles/Mixed entries import as individuals awaiting partner draw, and prior Brookside / Ladder ratings can be auto-assigned on import.'
              : 'Upload 1 combined CSV or select multiple per-event ClubSolution exports. Columns ("Titel", "Member ID", "Name", "Email", "Comment") are auto-detected, and requested doubles partners in Comments are automatically matched for review below (with manual pairing or solo fallback).'}
          </Text>

          <View style={styles.pillRow}>
            {(
              [
                { key: "auto", label: "Auto-detect (Titel)" },
                ...EVENTS,
              ] as const
            ).map((ev) => {
              const active = csvEventKey === ev.key;
              return (
                <Pressable
                  key={ev.key}
                  onPress={() => {
                    setCsvEventKey(ev.key);
                    setPreview(null);
                    setMapping(null);
                  }}
                  style={[
                    styles.miniPill,
                    active && {
                      backgroundColor: theme.primary,
                      borderColor: theme.primary,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.miniPillText,
                      active && styles.miniPillTextActive,
                    ]}
                  >
                    {ev.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          {Platform.OS === "web" ? (
            <View style={styles.filePickerWrap}>
              <Text style={styles.fieldLabel}>Upload CSV file(s):</Text>
              <input
                type="file"
                accept=".csv,text/csv"
                multiple
                onChange={handleWebFileSelected}
              />
              {loadedFiles.length > 0 ? (
                <Text style={styles.loadedFilesText}>
                  Loaded {loadedFiles.length} file(s): {loadedFiles.join(", ")}
                </Text>
              ) : null}
            </View>
          ) : null}

          <TextInput
            value={csvText}
            onChangeText={(txt) => {
              setCsvText(txt);
              setLoadedFiles([]);
              setPreview(null);
            }}
            multiline
            numberOfLines={6}
            placeholder={
              '"Titel","Member ID","Name","Email","Mobile","Comment","Outstanding",\n"Brookside: Men\'s Doubles","1094","Antonio Agresta","antonio@example.com","07700 900101","","0.00",\n...'
            }
            placeholderTextColor={colors.textMuted}
            style={styles.csvTextArea}
          />

          <View style={styles.actionRow}>
            <Button
              label="Preview & Match Identities"
              variant="secondary"
              size="sm"
              disabled={!csvText.trim()}
              loading={csvPreviewMutation.isPending}
              onPress={() => csvPreviewMutation.mutate(mapping)}
            />
            {csvText.trim() ? (
              <Button
                label="Clear"
                variant="outline"
                size="sm"
                onPress={() => {
                  setCsvText("");
                  setLoadedFiles([]);
                  setPreview(null);
                  setMapping(null);
                }}
              />
            ) : null}
          </View>

          {preview ? (
            <View style={styles.previewWrap}>
              {/* Column Mapper Bar */}
              <View style={styles.mapperBox}>
                <Text style={styles.mapperTitle}>
                  Detected Column Mapping (click to cycle if needed)
                </Text>
                <View style={styles.mapperGrid}>
                  {(
                    [
                      ["event_col", "Event / Titel"],
                      ["member_id_col", "Member ID"],
                      ["name_col", "Name"],
                      ["first_name_col", "First Name"],
                      ["last_name_col", "Last Name"],
                      ["partner_name_col", "Partner"],
                      ["email_col", "Email"],
                      ["notes_col", "Comment"],
                      ...(hasHandicap
                        ? ([
                            ["team_col", "Club Team"],
                            ["grade_col", "Grade"],
                          ] as const)
                        : ([] as const)),
                    ] as const
                  ).map(([fieldKey, fieldLabel]) => {
                    const currentVal =
                      (mapping?.[fieldKey] as string | null | undefined) ?? null;
                    return (
                      <Pressable
                        key={fieldKey}
                        onPress={() => {
                          const opts: (string | null)[] = [
                            null,
                            ...preview.headers,
                          ];
                          const idx = opts.indexOf(currentVal);
                          const nextVal = opts[(idx + 1) % opts.length];
                          const updated: OrganiserCsvMappingIn = {
                            ...(mapping ?? {}),
                            [fieldKey]: nextVal,
                          };
                          setMapping(updated);
                          csvPreviewMutation.mutate(updated);
                        }}
                        style={styles.mapperChip}
                      >
                        <Text style={styles.mapperChipLabel}>{fieldLabel}:</Text>
                        <Text style={styles.mapperChipVal}>
                          {currentVal || "(none)"}
                        </Text>
                      </Pressable>
                    );
                  })}
                </View>
              </View>

              <View style={styles.kpiRow}>
                <Badge
                  label={`${personGroups.length} People (${preview.total_rows} Entries)`}
                  variant="navy"
                />
                <Badge
                  label={`${matchedPeopleCount} People Matched`}
                  variant="green"
                />
                <Badge
                  label={`${needsReviewPeopleCount} Need Identity`}
                  variant={needsReviewPeopleCount > 0 ? "amber" : "neutral"}
                />
                <Badge
                  label={`${preview.duplicates} Already in Draw`}
                  variant="neutral"
                />
                {preview.filtered_out_rows ? (
                  <Badge
                    label={`${preview.filtered_out_rows} Other Event(s) Filtered`}
                    variant="neutral"
                  />
                ) : null}
              </View>

              {preview.events_detected &&
              Object.keys(preview.events_detected).length > 0 ? (
                <View style={styles.kpiRow}>
                  {Object.entries(preview.events_detected).map(([evKey, cnt]) => {
                    const evLbl =
                      EVENTS.find((e) => e.key === evKey)?.label ?? evKey;
                    return (
                      <Badge
                        key={evKey}
                        label={`${evLbl}: ${cnt}`}
                        variant="blue"
                      />
                    );
                  })}
                </View>
              ) : null}

              {Platform.OS === "web" ? (
                <div style={{ overflowX: "auto", width: "100%", border: "1px solid #E2E8F0", borderRadius: 8 }}>
                  <table style={importTableStyle}>
                    <thead>
                      <tr style={{ backgroundColor: "#F1F5F9", borderBottom: "2px solid #CBD5E1" }}>
                        <th style={importThStyle}>Player</th>
                        <th style={importThStyle}>Events (click to skip)</th>
                        <th style={{ ...importThStyle, width: 58, textAlign: "center" }}>M/W</th>
                        {hasHandicap ? (
                          <th style={{ ...importThStyle, width: 64, textAlign: "center" }}>Auto</th>
                        ) : null}
                        <th style={importThStyle}>Match</th>
                        <th style={{ ...importThStyle, width: 46, textAlign: "center" }}>Skip</th>
                      </tr>
                    </thead>
                    <tbody>
                      {personGroups.map((grp, grpIdx) => {
                        const allSkipped = grp.rows.every((r) => Boolean(skippedRows[r.row_index]));
                        const curGender = personGenders[grp.groupKey] ?? grp.inferredGender ?? "";
                        const needsGenderWarning =
                          !grp.isPairRow &&
                          !curGender &&
                          grp.rows.some(
                            (r) => r.event_key === "mixed_doubles" && !skippedRows[r.row_index]
                          );
                        const memberEntries = grp.isPairRow
                          ? grp.rows[0].members.map((m, mIdx) => ({
                              selKey: `${grp.rows[0].row_index}:${mIdx}`,
                              m,
                            }))
                          : grp.primaryMember
                          ? [{ selKey: grp.groupKey, m: grp.primaryMember }]
                          : [];

                        return (
                          <tr
                            key={grp.groupKey}
                            style={{
                              backgroundColor: grpIdx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                              borderBottom: "1px solid #E2E8F0",
                              opacity: allSkipped ? 0.5 : 1,
                            }}
                          >
                            <td style={importTdStyle} title={grp.email || undefined}>
                              <div style={{ fontWeight: 700, color: "#0F172A" }}>
                                {grp.rawDisplay}
                              </div>
                              {grp.email ? (
                                <div style={{ fontSize: 11, color: "#64748B" }}>
                                  {grp.email}
                                </div>
                              ) : null}
                            </td>

                            <td style={importTdStyle}>
                              <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                                {grp.rows.map((r) => {
                                  const rowSkipped = Boolean(skippedRows[r.row_index]);
                                  return (
                                    <button
                                      key={r.row_index}
                                      type="button"
                                      onClick={() =>
                                        setSkippedRows((prev) => ({
                                          ...prev,
                                          [r.row_index]: !prev[r.row_index],
                                        }))
                                      }
                                      title={
                                        r.warnings?.length
                                          ? r.warnings.join(" ")
                                          : "Click to toggle skip for this event"
                                      }
                                      style={{
                                        fontSize: 11,
                                        fontWeight: 700,
                                        padding: "2px 7px",
                                        borderRadius: 4,
                                        cursor: "pointer",
                                        border: rowSkipped
                                          ? "1px solid #E2E8F0"
                                          : r.already_in_draw
                                          ? "1px solid #CBD5E1"
                                          : "1px solid #BFDBFE",
                                        backgroundColor: rowSkipped
                                          ? "#F1F5F9"
                                          : r.already_in_draw
                                          ? "#F8FAFC"
                                          : "#EFF6FF",
                                        color: rowSkipped ? "#94A3B8" : "#1E3A8A",
                                        textDecoration: rowSkipped ? "line-through" : "none",
                                      }}
                                    >
                                      {r.event_label || "Unmapped"}
                                      {r.already_in_draw ? " · In" : ""}
                                    </button>
                                  );
                                })}
                              </div>
                            </td>

                            <td style={{ ...importTdStyle, textAlign: "center" }}>
                              {!grp.isPairRow ? (
                                <select
                                  value={curGender}
                                  onChange={(e) =>
                                    setPersonGenders((prev) => ({
                                      ...prev,
                                      [grp.groupKey]: e.target.value,
                                    }))
                                  }
                                  title={
                                    needsGenderWarning
                                      ? "Pick M or W so Mixed draw can pair opposite genders"
                                      : "Men / Women"
                                  }
                                  style={{
                                    fontSize: 12,
                                    fontWeight: 700,
                                    padding: "3px 4px",
                                    borderRadius: 4,
                                    border: needsGenderWarning
                                      ? "1px solid #F59E0B"
                                      : "1px solid #CBD5E1",
                                    backgroundColor: needsGenderWarning
                                      ? "#FEF3C7"
                                      : "#FFFFFF",
                                    color: "#0F172A",
                                  }}
                                >
                                  <option value="">?</option>
                                  <option value="men">M</option>
                                  <option value="women">W</option>
                                </select>
                              ) : (
                                "—"
                              )}
                            </td>

                            {hasHandicap ? (
                              <td
                                style={{ ...importTdStyle, textAlign: "center" }}
                                title={grp.autoGradeSource || "No auto rating"}
                              >
                                {grp.autoGrade ? (
                                  <span
                                    style={{
                                      display: "inline-block",
                                      fontSize: 12,
                                      fontWeight: 800,
                                      padding: "2px 7px",
                                      borderRadius: 4,
                                      backgroundColor:
                                        grp.autoGrade !== "TBC" ? "#DCFCE7" : "#FEF3C7",
                                      color:
                                        grp.autoGrade !== "TBC" ? "#166534" : "#92400E",
                                    }}
                                  >
                                    {grp.autoGrade}
                                  </span>
                                ) : (
                                  "—"
                                )}
                              </td>
                            ) : null}

                            <td style={importTdStyle}>
                              {allSkipped ? (
                                <span style={{ fontSize: 12, color: "#94A3B8" }}>
                                  Skipped
                                </span>
                              ) : (
                                <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                                  {memberEntries.map(({ selKey, m }) => {
                                    const chosen = rowSelections[selKey];
                                    return (
                                      <div
                                        key={selKey}
                                        style={{
                                          display: "flex",
                                          flexWrap: "wrap",
                                          alignItems: "center",
                                          gap: 5,
                                        }}
                                      >
                                        {chosen ? (
                                          <>
                                            <span
                                              style={{
                                                fontSize: 12,
                                                fontWeight: 700,
                                                color: "#15803D",
                                              }}
                                              title={m.match_method ? `Match: ${m.match_method}` : ""}
                                            >
                                              ✓ {chosen.label}
                                            </span>
                                            <button
                                              type="button"
                                              onClick={() => {
                                                setSearchQuery(m.raw_name);
                                                setNewFirst(m.raw_name.split(" ")[0] || "");
                                                setNewLast(
                                                  m.raw_name.split(" ").slice(1).join(" ")
                                                );
                                                setNewGender(curGender);
                                                setPickerTarget({
                                                  selKey,
                                                  groupKey: grp.groupKey,
                                                  rawName: m.raw_name,
                                                });
                                              }}
                                              style={tinyLinkBtnStyle}
                                            >
                                              Edit
                                            </button>
                                          </>
                                        ) : (
                                          <>
                                            {m.candidates.slice(0, 2).map((cand, ci) => (
                                              <button
                                                key={ci}
                                                type="button"
                                                onClick={() =>
                                                  setRowSelections((prev) => ({
                                                    ...prev,
                                                    [selKey]: {
                                                      competitor_id:
                                                        cand.competitor_id ?? null,
                                                      ladder_player_id:
                                                        cand.ladder_player_id ?? null,
                                                      raw_name: m.raw_name,
                                                      label: cand.display_name,
                                                    },
                                                  }))
                                                }
                                                style={candBtnStyle}
                                              >
                                                {cand.display_name} (
                                                {Math.round(cand.score * 100)}%)
                                              </button>
                                            ))}
                                            <button
                                              type="button"
                                              onClick={() =>
                                                setRowSelections((prev) => ({
                                                  ...prev,
                                                  [selKey]: {
                                                    competitor_id: null,
                                                    ladder_player_id: null,
                                                    raw_name: m.raw_name,
                                                    label: `${m.raw_name} (New)`,
                                                    create_new: true,
                                                  },
                                                }))
                                              }
                                              style={createNewBtnStyle}
                                            >
                                              + New
                                            </button>
                                            <button
                                              type="button"
                                              onClick={() => {
                                                setSearchQuery(m.raw_name);
                                                setNewFirst(m.raw_name.split(" ")[0] || "");
                                                setNewLast(
                                                  m.raw_name.split(" ").slice(1).join(" ")
                                                );
                                                setNewGender(curGender);
                                                setPickerTarget({
                                                  selKey,
                                                  groupKey: grp.groupKey,
                                                  rawName: m.raw_name,
                                                });
                                              }}
                                              style={tinyLinkBtnStyle}
                                            >
                                              Search
                                            </button>
                                          </>
                                        )}
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                            </td>

                            <td style={{ ...importTdStyle, textAlign: "center" }}>
                              <input
                                type="checkbox"
                                checked={allSkipped}
                                onChange={() =>
                                  setSkippedRows((prev) => {
                                    const next = { ...prev };
                                    const nextVal = !allSkipped;
                                    for (const r of grp.rows) {
                                      next[r.row_index] = nextVal;
                                    }
                                    return next;
                                  })
                                }
                              />
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                personGroups.map((grp) => {
                  const allSkipped = grp.rows.every((r) => Boolean(skippedRows[r.row_index]));
                  return (
                    <View
                      key={grp.groupKey}
                      style={[styles.previewRow, allSkipped && styles.previewRowSkipped]}
                    >
                      <Text style={styles.previewRowTitle}>{grp.rawDisplay}</Text>
                    </View>
                  );
                })
              )}

              {/* Doubles Partnerships (from Comments) for Non-Handicap Draws */}
              {!hasHandicap &&
              preview.doubles_pairings &&
              preview.doubles_pairings.length > 0 ? (
                <DoublesCommentPairingsReview
                  pairings={preview.doubles_pairings}
                  previewRows={preview.rows}
                  rowSelections={rowSelections}
                  personGenders={personGenders}
                  skippedRows={skippedRows}
                  acceptedPairIds={acceptedPairIds}
                  manualPreviewPairs={manualPreviewPairs}
                  onToggleAcceptedPair={(pairId, nextVal) =>
                    setAcceptedPairIds((prev) => ({ ...prev, [pairId]: nextVal }))
                  }
                  onAddManualPair={(evKey, rowIndexA, rowIndexB) =>
                    setManualPreviewPairs((prev) => ({
                      ...prev,
                      [evKey]: [
                        ...(prev[evKey] ?? []),
                        {
                          id: `manual:${evKey}:${rowIndexA}:${rowIndexB}`,
                          rowIndexA,
                          rowIndexB,
                        },
                      ],
                    }))
                  }
                  onRemoveManualPair={(evKey, pairId) =>
                    setManualPreviewPairs((prev) => ({
                      ...prev,
                      [evKey]: (prev[evKey] ?? []).filter(
                        (mp) => mp.id !== pairId
                      ),
                    }))
                  }
                />
              ) : null}

              <View style={styles.commitBar}>
                <View style={{ flex: 1, gap: 6 }}>
                  {hasHandicap ? (
                    <Pressable
                      onPress={() => setAutoAssignRatings((prev) => !prev)}
                      style={styles.toggleRow}
                    >
                      <Ionicons
                        name={
                          autoAssignRatings ? "checkbox" : "square-outline"
                        }
                        size={18}
                        color={
                          autoAssignRatings
                            ? theme.primary
                            : colors.textMuted
                        }
                      />
                      <Text style={styles.toggleText}>
                        Auto-assign ratings from prior {competitionName} &amp;
                        Ladder/Team (leave newcomers as TBC)
                      </Text>
                    </Pressable>
                  ) : null}
                  <Text style={styles.commitHint}>
                    {unresolvedCommitCount > 0
                      ? `${unresolvedCommitCount} included row(s) still need identity resolution.`
                      : !hasHandicap &&
                        (committedPairsCount > 0 || unpairedSolosTotal > 0)
                      ? `All included rows resolved — ${committedPairsCount} doubles pair${
                          committedPairsCount === 1 ? "" : "s"
                        } ready${
                          unpairedSolosTotal > 0
                            ? `; ${unpairedSolosTotal} solo entrant${
                                unpairedSolosTotal === 1 ? "" : "s"
                              } awaiting partner (${unpairedSolosByEvent
                                .map((s) => `${s.count} ${s.eventLabel}`)
                                .join(", ")})`
                            : ""
                        }.`
                      : "All included rows are resolved and ready to commit."}
                  </Text>
                </View>
                <Button
                  label={
                    hasHandicap
                      ? "Commit Entries to Draw & Ratings"
                      : "Commit Entries to Draw"
                  }
                  variant="primary"
                  disabled={!canCommitCsv || unresolvedCommitCount > 0}
                  loading={csvCommitMutation.isPending}
                  onPress={() => csvCommitMutation.mutate()}
                />
              </View>
            </View>
          ) : null}
        </Card>
      ) : null}

      {/* 2. ADD LATE ENTRY */}
      {mode === "late" ? (
        <Card style={styles.panelCard}>
          <Text style={styles.panelTitle}>
            Add Late / Missed Entry ({competitionName} {year})
          </Text>
          <Text style={styles.panelSub}>
            {hasHandicap
              ? "Search existing competitors or unlinked Singles Ladder players (or create a new player) and add them directly to Ratings & Draw."
              : "Search existing competitors or unlinked Singles Ladder players (or create a new player) and add them directly to the Draw."}
          </Text>

          <View style={styles.pillRow}>
            {EVENTS.map((ev) => {
              const active = lateEventKey === ev.key;
              return (
                <Pressable
                  key={ev.key}
                  onPress={() => {
                    setLateEventKey(ev.key);
                    setLateSlot2(null);
                  }}
                  style={[
                    styles.miniPill,
                    active && {
                      backgroundColor: theme.primary,
                      borderColor: theme.primary,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.miniPillText,
                      active && styles.miniPillTextActive,
                    ]}
                  >
                    {ev.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          <View style={styles.latePlayersGrid}>
            <Pressable
              onPress={() => {
                setSearchQuery("");
                setLatePickerSlot(1);
              }}
              style={styles.playerPickBtn}
            >
              <Text style={styles.fieldLabel}>
                {lateEvDef.isDoubles ? "Player 1" : "Player"}
              </Text>
              <Text style={styles.playerPickVal}>
                {lateSlot1 ? lateSlot1.label : "Select or create player..."}
              </Text>
            </Pressable>

            {lateEvDef.isDoubles ? (
              <Pressable
                onPress={() => {
                  setSearchQuery("");
                  setLatePickerSlot(2);
                }}
                style={styles.playerPickBtn}
              >
                <Text style={styles.fieldLabel}>
                  {hasHandicap
                    ? "Player 2 (Optional — leave blank if awaiting partner draw)"
                    : "Player 2 (Partner — optional if solo)"}
                </Text>
                <Text style={styles.playerPickVal}>
                  {lateSlot2
                    ? lateSlot2.label
                    : hasHandicap
                    ? "Leave blank or select partner..."
                    : "Select partner or leave blank if solo..."}
                </Text>
              </Pressable>
            ) : null}
          </View>

          {hasHandicap ? (
            <>
              <Text style={styles.fieldLabel}>Initial Grade (or TBC to let engine suggest)</Text>
              <View style={styles.pillRow}>
                {GRADES.map((g) => {
                  const active = lateGrade === g;
                  return (
                    <Pressable
                      key={g}
                      onPress={() => setLateGrade(g)}
                      style={[
                        styles.miniPill,
                        active && styles.miniPillActive,
                      ]}
                    >
                      <Text
                        style={[
                          styles.miniPillText,
                          active && styles.miniPillTextActive,
                        ]}
                      >
                        {g}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
            </>
          ) : null}

          <TextInput
            value={lateReason}
            onChangeText={setLateReason}
            placeholder="Optional coach note / late entry reason..."
            placeholderTextColor={colors.textMuted}
            style={styles.inlineInput}
          />

          <Button
            label={`Add to ${lateEvDef.label}`}
            disabled={!lateSlot1}
            loading={lateEntryMutation.isPending}
            onPress={() => lateEntryMutation.mutate()}
          />
        </Card>
      ) : null}

      {/* 3. DROPOUTS & PARTNER SWAPS */}
      {mode === "entrants" ? (
        <Card style={styles.panelCard}>
          <Text style={styles.panelTitle}>
            Manage Draw Entrants, Dropouts &amp; Partner Swaps
          </Text>
          {draws.length === 0 ? (
            <EmptyState
              title="No Draws Created Yet"
              message={`Import a CSV or add a late entry to create draws for ${competitionName} ${year}.`}
            />
          ) : (
            <>
              <ScrollView
                horizontal
                showsHorizontalScrollIndicator={false}
                contentContainerStyle={styles.pillRow}
              >
                {draws.map((d) => {
                  const active = d.slug === manageDrawSlug;
                  return (
                    <Pressable
                      key={d.id}
                      onPress={() => setManageDrawSlug(d.slug)}
                      style={[
                        styles.miniPill,
                        active && {
                          backgroundColor: theme.primary,
                          borderColor: theme.primary,
                        },
                      ]}
                    >
                      <Text
                        style={[
                          styles.miniPillText,
                          active && styles.miniPillTextActive,
                        ]}
                      >
                        {d.name} ({d.entrants_count})
                      </Text>
                    </Pressable>
                  );
                })}
              </ScrollView>

              {drawEntrantsQuery.isLoading ? (
                <LoadingState label="Loading draw entrants..." />
              ) : (
                <View style={styles.list}>
                  {(drawEntrantsQuery.data?.entrants ?? [])
                    .filter((e) => !e.is_bye)
                    .map((ent) => (
                      <View key={ent.id} style={styles.entrantManageRow}>
                        <View style={{ flex: 1, gap: 4 }}>
                          <View
                            style={{
                              flexDirection: "row",
                              flexWrap: "wrap",
                              alignItems: "center",
                              gap: 6,
                            }}
                          >
                            <Text style={styles.previewRowTitle}>
                              {ent.display_label}
                              {hasHandicap && ent.effective_grade
                                ? ` · Grade ${ent.effective_grade}`
                                : ""}
                            </Text>
                            {drawEntrantsQuery.data?.draw.is_doubles &&
                            !ent.members.some((m) => m.slot === 2) ? (
                              <Badge
                                label={`Solo — Needs Partner in ${drawEntrantsQuery.data.draw.name}`}
                                variant="amber"
                              />
                            ) : null}
                          </View>
                          <View style={styles.pillRow}>
                            {ent.members.map((m) => (
                              <Pressable
                                key={m.slot}
                                onPress={() => {
                                  setSearchQuery("");
                                  setSwapTarget({ entrant: ent, slot: m.slot });
                                }}
                                style={styles.miniPill}
                              >
                                <Text style={styles.miniPillText}>
                                  Swap Slot {m.slot} ({m.display_name || m.raw_name})
                                </Text>
                              </Pressable>
                            ))}
                            {drawEntrantsQuery.data?.draw.is_doubles &&
                            !ent.members.some((m) => m.slot === 2) ? (
                              <Pressable
                                onPress={() => {
                                  setSearchQuery("");
                                  setSwapTarget({ entrant: ent, slot: 2 });
                                }}
                                style={[styles.miniPill, styles.assignPartnerPill]}
                              >
                                <Text style={styles.assignPartnerPillText}>
                                  + Assign Partner (Slot 2)
                                </Text>
                              </Pressable>
                            ) : null}
                          </View>
                        </View>

                        <View style={styles.actionRow}>
                          <Button
                            label="Withdraw (W/O)"
                            size="sm"
                            variant="outline"
                            loading={withdrawEntrantMutation.isPending}
                            onPress={() => withdrawEntrantMutation.mutate(ent.id)}
                          />
                          <Button
                            label="Remove"
                            size="sm"
                            variant="danger"
                            loading={deleteEntrantMutation.isPending}
                            onPress={() => deleteEntrantMutation.mutate(ent.id)}
                          />
                        </View>
                      </View>
                    ))}
                </View>
              )}
            </>
          )}
        </Card>
      ) : null}

      {/* Shared People Search + Create Modal */}
      <Modal
        visible={Boolean(pickerTarget || latePickerSlot || swapTarget)}
        transparent
        animationType="fade"
        onRequestClose={() => {
          setPickerTarget(null);
          setLatePickerSlot(null);
          setSwapTarget(null);
        }}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => {
            setPickerTarget(null);
            setLatePickerSlot(null);
            setSwapTarget(null);
          }}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Select or Create Player</Text>
              <Pressable
                onPress={() => {
                  setPickerTarget(null);
                  setLatePickerSlot(null);
                  setSwapTarget(null);
                }}
                hitSlop={8}
              >
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            <TextInput
              value={searchQuery}
              onChangeText={setSearchQuery}
              placeholder="Search competitors & ladder players..."
              placeholderTextColor={colors.textMuted}
              style={styles.inlineInput}
              autoFocus
            />

            <ScrollView style={styles.searchResultsScroll}>
              {searchQuery.trim().length < 2 ? (
                <Text style={styles.mutedHint}>
                  Type at least 2 characters to search club players.
                </Text>
              ) : peopleSearchQuery.isLoading ? (
                <ActivityIndicator size="small" color={colors.navy} />
              ) : (peopleSearchQuery.data ?? []).length === 0 ? (
                <Text style={styles.mutedHint}>
                  No matches found. Create a new competitor below.
                </Text>
              ) : (
                (peopleSearchQuery.data ?? []).map((opt) => (
                  <Pressable
                    key={`${opt.kind}-${opt.competitor_id ?? opt.ladder_player_id}`}
                    onPress={() => handlePersonSelectedFromModal(opt)}
                    style={styles.searchOptionRow}
                  >
                    <View style={{ flex: 1 }}>
                      <Text style={styles.searchOptionName}>
                        {opt.display_name}
                      </Text>
                      <Text style={styles.searchOptionSub}>
                        {opt.competitor_id
                          ? "Existing Competitor"
                          : "Ladder Player (auto-links)"}
                        {opt.latest_ladder_div
                          ? ` · Div ${opt.latest_ladder_div}`
                          : ""}
                      </Text>
                    </View>
                    <Ionicons
                      name="add-circle-outline"
                      size={20}
                      color={colors.courtGreen}
                    />
                  </Pressable>
                ))
              )}
            </ScrollView>

            <View style={styles.newPersonBox}>
              <Text style={styles.newPersonTitle}>
                Or Create New Competitor
              </Text>
              <View style={styles.newPersonInputs}>
                <TextInput
                  value={newFirst}
                  onChangeText={setNewFirst}
                  placeholder="First name"
                  placeholderTextColor={colors.textMuted}
                  style={styles.inlineInput}
                />
                <TextInput
                  value={newLast}
                  onChangeText={setNewLast}
                  placeholder="Last name"
                  placeholderTextColor={colors.textMuted}
                  style={styles.inlineInput}
                />
              </View>
              <View style={styles.pillRow}>
                <Text style={styles.fieldLabel}>Gender:</Text>
                {(["men", "women"] as const).map((gOpt) => {
                  const activeG = newGender === gOpt;
                  return (
                    <Pressable
                      key={gOpt}
                      onPress={() => setNewGender(activeG ? "" : gOpt)}
                      style={[styles.miniPill, activeG && styles.miniPillActive]}
                    >
                      <Text
                        style={[
                          styles.miniPillText,
                          activeG && styles.miniPillTextActive,
                        ]}
                      >
                        {gOpt === "men" ? "Men" : "Women"}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
              <Button
                label="Use New Player"
                size="sm"
                variant="secondary"
                disabled={!newFirst.trim()}
                onPress={handleCreateNewFromModal}
              />
            </View>
          </Pressable>
        </Pressable>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.md,
  },
  noticeCard: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingVertical: spacing.sm,
  },
  noticeOk: {
    backgroundColor: colors.winBg,
    borderColor: "#BBF7D0",
  },
  noticeErr: {
    backgroundColor: colors.dangerSoft,
    borderColor: "#FECACA",
  },
  noticeText: {
    flex: 1,
    fontSize: 13,
    fontWeight: "700",
  },
  modeRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  modeBtn: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  modeBtnText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  modeBtnTextActive: {
    color: colors.white,
  },
  panelCard: {
    gap: spacing.md,
  },
  panelTitle: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  panelSub: {
    fontSize: 13,
    color: colors.textMuted,
  },
  pillRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  miniPill: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  miniPillActive: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  miniPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  miniPillTextActive: {
    color: colors.white,
  },
  filePickerWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  fieldLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  csvTextArea: {
    minHeight: 130,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    padding: spacing.md,
    fontSize: 13,
    color: colors.text,
    textAlignVertical: "top",
  },
  actionRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  previewWrap: {
    gap: spacing.md,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
  },
  mapperBox: {
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.md,
    padding: spacing.sm,
    gap: 6,
  },
  mapperTitle: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  mapperGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  mapperChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  mapperChipLabel: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
  },
  mapperChipVal: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.navy,
  },
  kpiRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  previewRow: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colors.bg,
  },
  previewRowSkipped: {
    opacity: 0.55,
  },
  previewRowTop: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  previewRowTitle: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  badgeLine: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  previewMembersWrap: {
    gap: 8,
  },
  previewMemberLine: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    backgroundColor: colors.surface,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.sm,
  },
  previewMemberRaw: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  matchedText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.courtGreen,
  },
  needsReviewText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.incompleteText,
  },
  candsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  candChip: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: radii.sm,
    backgroundColor: colors.clubBlueSoft,
    borderWidth: 1,
    borderColor: colors.clubBlue,
  },
  candChipText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.navy,
  },
  createNewChip: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: radii.sm,
    backgroundColor: colors.incompleteBg,
    borderWidth: 1,
    borderColor: "#FDE68A",
  },
  createNewChipText: {
    fontSize: 12,
    fontWeight: "700",
    color: "#92400E",
  },
  commitBar: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
  },
  commitHint: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  latePlayersGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  playerPickBtn: {
    flex: 1,
    minWidth: 220,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    padding: spacing.md,
    gap: 4,
  },
  playerPickVal: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
  },
  inlineInput: {
    flex: 1,
    minWidth: 180,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: 10,
    paddingVertical: 8,
    fontSize: 13,
    color: colors.text,
  },
  list: {
    gap: spacing.sm,
  },
  entrantManageRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.bg,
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
    maxWidth: 480,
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
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  searchResultsScroll: {
    maxHeight: 200,
  },
  mutedHint: {
    fontSize: 13,
    color: colors.textMuted,
    paddingVertical: spacing.sm,
  },
  searchOptionRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingVertical: 9,
    paddingHorizontal: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  searchOptionName: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
  },
  searchOptionSub: {
    fontSize: 12,
    color: colors.textMuted,
  },
  newPersonBox: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
    gap: spacing.sm,
  },
  newPersonTitle: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.text,
  },
  newPersonInputs: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  loadedFilesText: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  warnBox: {
    gap: 4,
    paddingHorizontal: spacing.sm,
    paddingVertical: 6,
    borderRadius: radii.sm,
    backgroundColor: colors.incompleteBg,
  },
  toggleRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  toggleText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  assignPartnerPill: {
    backgroundColor: colors.clubBlueSoft,
    borderColor: colors.clubBlue,
  },
  assignPartnerPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.navy,
  },
  previewRowWarnGender: {
    borderColor: "#F59E0B",
  },
  genderPillGroup: {
    flexDirection: "row",
    gap: 4,
  },
  eventToggleChip: {
    paddingHorizontal: 9,
    paddingVertical: 4,
    borderRadius: radii.sm,
    backgroundColor: colors.clubBlueSoft,
    borderWidth: 1,
    borderColor: "#BFDBFE",
  },
  eventToggleChipSkipped: {
    backgroundColor: colors.surfaceMuted,
    borderColor: colors.border,
  },
  eventToggleChipText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.navy,
  },
  eventToggleChipTextSkipped: {
    color: colors.textMuted,
    textDecorationLine: "line-through",
  },
  pairingSection: {
    gap: spacing.md,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
  },
  pairingHeaderBlock: {
    gap: 2,
  },
  pairingSectionTitle: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
  },
  pairingSectionSub: {
    fontSize: 12,
    color: colors.textMuted,
    fontWeight: "500",
  },
  pairingEventCard: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    padding: spacing.sm + 2,
    gap: spacing.sm,
  },
  pairingEventHeader: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingHorizontal: spacing.sm + 2,
    paddingVertical: spacing.xs + 2,
    borderRadius: radii.sm,
    borderWidth: 1,
  },
  pairingEventTitle: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
  },
  eventFilterBar: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs + 2,
  },
  eventFilterPill: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    paddingHorizontal: spacing.sm + 2,
    paddingVertical: spacing.xs + 2,
    gap: 2,
  },
  eventFilterPillAllActive: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  eventFilterTitle: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.text,
  },
  eventFilterTitleAllActive: {
    color: "#FFFFFF",
  },
  eventFilterSub: {
    fontSize: 11,
    fontWeight: "600",
    color: colors.textMuted,
  },
  eventFilterSubAllActive: {
    color: "#CBD5E1",
  },
  kindMiniChip: {
    paddingHorizontal: 6,
    paddingVertical: 1,
    borderRadius: 4,
  },
  kindMiniChipText: {
    fontSize: 10,
    fontWeight: "800",
  },
  kindBadgePill: {
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: radii.sm,
    borderWidth: 1,
  },
  kindBadgePillText: {
    fontSize: 11,
    fontWeight: "800",
  },
  unpairedBox: {
    gap: 6,
    paddingTop: 4,
  },
  unpairedHeaderBar: {
    borderWidth: 1,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs + 2,
    gap: 2,
  },
  unpairedBoxTitle: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.text,
  },
  unpairedBoxSub: {
    fontSize: 11,
    fontWeight: "600",
    color: colors.textSecondary,
  },
});

const importTableStyle: React.CSSProperties = {
  width: "100%",
  borderCollapse: "collapse",
  fontSize: 12,
  fontFamily: "system-ui, -apple-system, sans-serif",
};

const importThStyle: React.CSSProperties = {
  textAlign: "left",
  padding: "6px 8px",
  fontSize: 11,
  fontWeight: 800,
  textTransform: "uppercase",
  letterSpacing: 0.3,
  color: "#475569",
  whiteSpace: "nowrap",
};

const importTdStyle: React.CSSProperties = {
  padding: "5px 8px",
  verticalAlign: "middle",
};

const tinyLinkBtnStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 700,
  padding: "2px 6px",
  borderRadius: 4,
  border: "1px solid #CBD5E1",
  backgroundColor: "#FFFFFF",
  color: "#334155",
  cursor: "pointer",
};

const candBtnStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 700,
  padding: "2px 6px",
  borderRadius: 4,
  border: "1px solid #93C5FD",
  backgroundColor: "#EFF6FF",
  color: "#1E3A8A",
  cursor: "pointer",
};

const createNewBtnStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 700,
  padding: "2px 6px",
  borderRadius: 4,
  border: "1px solid #FCD34D",
  backgroundColor: "#FEF3C7",
  color: "#92400E",
  cursor: "pointer",
};
