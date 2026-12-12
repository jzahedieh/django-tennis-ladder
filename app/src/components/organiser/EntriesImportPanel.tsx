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
  OrganiserCsvMappingIn,
  OrganiserCsvMemberPreviewOut,
  OrganiserCsvPreviewOut,
  OrganiserCsvRowPreviewOut,
  OrganiserDrawEntrantOptionOut,
  OrganiserDrawMetaOut,
  OrganiserPeopleSearchOptionOut,
} from "../../api/types";
import { BROOKSIDE_THEME } from "../../theme/competitionThemes";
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

export function EntriesImportPanel({
  year,
  draws,
  onWorkspaceChanged,
}: {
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
    queryKey: ["organiser-draw-entrants-manage", year, manageDrawSlug],
    enabled: Boolean(mode === "entrants" && manageDrawSlug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/brookside/{year}/draws/{draw_slug}/matches/",
        {
          params: { path: { year, draw_slug: manageDrawSlug } },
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
        "/v1/competitions/organiser/brookside/{year}/entries/csv-preview/",
        {
          params: { path: { year } },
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
      setRowSelections(initialSelections);
      setPersonGenders(initialGenders);
      setSkippedRows(initialSkipped);
      setNotice(null);
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const csvCommitMutation = useMutation({
    mutationFn: async () => {
      if (!preview) throw new Error("Run preview first.");
      const commitRows = preview.rows.map((row) => {
        const skip = Boolean(skippedRows[row.row_index]);
        const isPair = row.members.length > 1;
        const gKey = isPair
          ? `pair:${row.row_index}`
          : row.person_key || `row:${row.row_index}`;
        const genderVal = (!isPair ? personGenders[gKey] : "") || row.inferred_gender || "";
        const members = row.members.map((m, mIdx) => {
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
        });
        return {
          event_key: row.event_key || preview.event_key,
          members,
          parsed_team: row.parsed_team ?? null,
          grade: row.parsed_grade || "",
          notes: row.notes || "",
          skip,
        };
      });

      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/brookside/{year}/entries/csv-commit/",
        {
          params: { path: { year } },
          body: {
            event_key: preview.event_key,
            rows: commitRows,
            create_draw_if_missing: true,
            auto_assign_ratings: autoAssignRatings,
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
      const drawsLbl =
        res.draws_touched && res.draws_touched.length > 0
          ? res.draws_touched.join(", ")
          : res.draw_slug;
      setNotice({
        type: "ok",
        text: `Imported ${res.entrants_created} entrant(s) into ${drawsLbl} (${res.competitors_created} new player(s), ${res.ratings_created} rating(s) created, ${res.ratings_auto_assigned ?? 0} auto-rated from prior/engine, ${res.entrants_skipped_duplicate} duplicate(s) skipped).`,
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
        "/v1/competitions/organiser/brookside/{year}/entries/",
        {
          params: { path: { year } },
          body: {
            category: ev.category,
            is_doubles: ev.isDoubles,
            add_to_draw: true,
            competitor_ids: compIds,
            ladder_player_ids: lpIds,
            new_players: newPlayers,
            grade: lateGrade,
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
        text: `Added ${res.display_label} (${res.grade}) to ${res.draw_slug ?? "edition"}.`,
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
          body: { members: merged, also_save_edition_rating: true } as never,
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
        text: `Updated entrant: ${res.display_label} (${res.effective_grade || "TBC"}).`,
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
            also_save_edition_rating: true,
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
        files.map(async (f) => ({
          name: f.name,
          text: (await f.text()).replace(/^\uFEFF/, ""),
        }))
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
                  backgroundColor: BROOKSIDE_THEME.accent,
                  borderColor: BROOKSIDE_THEME.accent,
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
            Import ClubSolution Signups (Brookside {year})
          </Text>
          <Text style={styles.panelSub}>
            Upload 1 combined CSV or select multiple per-event ClubSolution exports.
            Columns (&quot;Titel&quot;, &quot;Name&quot;, &quot;Email&quot;, &quot;Comment&quot;) are auto-detected,
            Doubles/Mixed entries import as individuals awaiting partner draw, and
            prior Brookside / Ladder ratings can be auto-assigned on import.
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
                      backgroundColor: BROOKSIDE_THEME.primary,
                      borderColor: BROOKSIDE_THEME.primary,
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
                      ["name_col", "Name"],
                      ["first_name_col", "First Name"],
                      ["last_name_col", "Last Name"],
                      ["partner_name_col", "Partner"],
                      ["email_col", "Email"],
                      ["team_col", "Club Team"],
                      ["grade_col", "Grade"],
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

              {personGroups.map((grp) => {
                const allSkipped = grp.rows.every((r) => Boolean(skippedRows[r.row_index]));
                const curGender = personGenders[grp.groupKey] ?? grp.inferredGender ?? "";
                const needsGenderWarning =
                  !grp.isPairRow &&
                  !curGender &&
                  grp.rows.some((r) => r.event_key === "mixed_doubles" && !skippedRows[r.row_index]);

                return (
                  <View
                    key={grp.groupKey}
                    style={[
                      styles.previewRow,
                      allSkipped && styles.previewRowSkipped,
                      needsGenderWarning && styles.previewRowWarnGender,
                    ]}
                  >
                    <View style={styles.previewRowTop}>
                      <View style={{ flex: 1, minWidth: 200, gap: 2 }}>
                        <Text style={styles.previewRowTitle}>
                          {grp.rawDisplay}
                        </Text>
                        {grp.email ? (
                          <Text style={styles.previewMemberRaw}>
                            {grp.email}
                          </Text>
                        ) : null}
                      </View>
                      <View style={styles.badgeLine}>
                        {grp.autoGradeSource ? (
                          <Badge
                            label={grp.autoGradeSource}
                            variant={
                              grp.autoGrade && grp.autoGrade !== "TBC"
                                ? "green"
                                : "amber"
                            }
                          />
                        ) : null}
                        {grp.parsedTeam !== null ? (
                          <Badge
                            label={
                              grp.parsedTeam === 0
                                ? "Social"
                                : `Team ${grp.parsedTeam}`
                            }
                            variant="blue"
                          />
                        ) : null}
                        {!grp.isPairRow ? (
                          <View style={styles.genderPillGroup}>
                            {(["men", "women"] as const).map((gOpt) => {
                              const activeG = curGender === gOpt;
                              return (
                                <Pressable
                                  key={gOpt}
                                  onPress={() =>
                                    setPersonGenders((prev) => ({
                                      ...prev,
                                      [grp.groupKey]: gOpt,
                                    }))
                                  }
                                  style={[
                                    styles.miniPill,
                                    activeG && styles.miniPillActive,
                                  ]}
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
                        ) : null}
                        <Pressable
                          onPress={() =>
                            setSkippedRows((prev) => {
                              const next = { ...prev };
                              const nextVal = !allSkipped;
                              for (const r of grp.rows) {
                                next[r.row_index] = nextVal;
                              }
                              return next;
                            })
                          }
                          style={styles.miniPill}
                        >
                          <Text style={styles.miniPillText}>
                            {allSkipped ? "Include" : "Skip"}
                          </Text>
                        </Pressable>
                      </View>
                    </View>

                    {/* Entered events for this person (click pill to toggle individual event skip) */}
                    <View style={styles.badgeLine}>
                      {grp.rows.map((r) => {
                        const rowSkipped = Boolean(skippedRows[r.row_index]);
                        return (
                          <Pressable
                            key={r.row_index}
                            onPress={() =>
                              setSkippedRows((prev) => ({
                                ...prev,
                                [r.row_index]: !prev[r.row_index],
                              }))
                            }
                            style={[
                              styles.eventToggleChip,
                              rowSkipped && styles.eventToggleChipSkipped,
                            ]}
                          >
                            <Text
                              style={[
                                styles.eventToggleChipText,
                                rowSkipped && styles.eventToggleChipTextSkipped,
                              ]}
                            >
                              {r.event_label || "Unmapped"}
                              {r.awaiting_partner ? " (Solo)" : ""}
                              {r.already_in_draw ? " · In Draw" : ""}
                              {r.parsed_grade ? ` · ${r.parsed_grade}` : ""}
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>

                    {needsGenderWarning ? (
                      <Text style={styles.needsReviewText}>
                        ⚠ Pick Men or Women above so Mixed partner pairing can match opposite genders.
                      </Text>
                    ) : null}

                    {grp.rows.some((r) => r.warnings && r.warnings.length > 0) ? (
                      <View style={styles.warnBox}>
                        {grp.rows.flatMap((r) =>
                          (r.warnings || []).map((w, wi) => (
                            <Text key={`${r.row_index}-${wi}`} style={styles.needsReviewText}>
                              ⚠ {w}
                            </Text>
                          ))
                        )}
                      </View>
                    ) : null}

                    {!allSkipped ? (
                      <View style={styles.previewMembersWrap}>
                        {(grp.isPairRow
                          ? grp.rows[0].members.map((m, mIdx) => ({
                              selKey: `${grp.rows[0].row_index}:${mIdx}`,
                              m,
                            }))
                          : grp.primaryMember
                          ? [{ selKey: grp.groupKey, m: grp.primaryMember }]
                          : []
                        ).map(({ selKey, m }) => {
                          const chosen = rowSelections[selKey];
                          return (
                            <View key={selKey} style={styles.previewMemberLine}>
                              <View style={{ flex: 1, gap: 4 }}>
                                {chosen ? (
                                  <Text style={styles.matchedText}>
                                    ✓ Assigned: {chosen.label}
                                    {m.match_method ? ` [${m.match_method}]` : ""}
                                  </Text>
                                ) : (
                                  <View style={styles.candsRow}>
                                    <Text style={styles.needsReviewText}>
                                      Needs match:
                                    </Text>
                                    {m.candidates.map((cand, ci) => (
                                      <Pressable
                                        key={ci}
                                        onPress={() =>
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
                                        style={styles.candChip}
                                      >
                                        <Text style={styles.candChipText}>
                                          {cand.display_name} (
                                          {Math.round(cand.score * 100)}%)
                                        </Text>
                                      </Pressable>
                                    ))}
                                    <Pressable
                                      onPress={() =>
                                        setRowSelections((prev) => ({
                                          ...prev,
                                          [selKey]: {
                                            competitor_id: null,
                                            ladder_player_id: null,
                                            raw_name: m.raw_name,
                                            label: `${m.raw_name} (Create New)`,
                                            create_new: true,
                                          },
                                        }))
                                      }
                                      style={styles.createNewChip}
                                    >
                                      <Text style={styles.createNewChipText}>
                                        + Create New &quot;{m.raw_name}&quot;
                                      </Text>
                                    </Pressable>
                                  </View>
                                )}
                              </View>
                              <Button
                                label={chosen ? "Change" : "Search"}
                                size="sm"
                                variant="outline"
                                onPress={() => {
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
                              />
                            </View>
                          );
                        })}
                      </View>
                    ) : null}
                  </View>
                );
              })}

              <View style={styles.commitBar}>
                <View style={{ flex: 1, gap: 6 }}>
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
                          ? BROOKSIDE_THEME.primary
                          : colors.textMuted
                      }
                    />
                    <Text style={styles.toggleText}>
                      Auto-assign ratings from prior Brookside &amp; Ladder/Team
                      (leave newcomers as TBC)
                    </Text>
                  </Pressable>
                  <Text style={styles.commitHint}>
                    {unresolvedCommitCount > 0
                      ? `${unresolvedCommitCount} included row(s) still need identity resolution.`
                      : "All included rows are resolved and ready to commit."}
                  </Text>
                </View>
                <Button
                  label="Commit Entries to Draw & Ratings"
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
            Add Late / Missed Entry (Brookside {year})
          </Text>
          <Text style={styles.panelSub}>
            Search existing competitors or unlinked Singles Ladder players (or
            create a new player) and add them directly to Ratings &amp; Draw.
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
                      backgroundColor: BROOKSIDE_THEME.primary,
                      borderColor: BROOKSIDE_THEME.primary,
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
                  Player 2 (Optional — leave blank if awaiting partner draw)
                </Text>
                <Text style={styles.playerPickVal}>
                  {lateSlot2
                    ? lateSlot2.label
                    : "Leave blank or select partner..."}
                </Text>
              </Pressable>
            ) : null}
          </View>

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
              message={`Import a CSV or add a late entry to create draws for Brookside ${year}.`}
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
                          backgroundColor: BROOKSIDE_THEME.primary,
                          borderColor: BROOKSIDE_THEME.primary,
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
                          <Text style={styles.previewRowTitle}>
                            {ent.display_label}
                            {ent.effective_grade
                              ? ` · Grade ${ent.effective_grade}`
                              : ""}
                          </Text>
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
});
