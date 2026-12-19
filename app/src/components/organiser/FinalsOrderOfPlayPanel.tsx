import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import React, { useEffect, useMemo, useState } from "react";
import { Platform, Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { apiClient, extractApiError } from "../../api/client";
import type { OrganiserFinalsScheduleMatchOut } from "../../api/types";
import {
  SUGGESTED_FINALS_COURTS,
  autoOrderFinalsSlots,
  buildWhatsAppShareUrl,
  formatLongFinalsDate,
} from "../../competitions/finalsSchedule";
import type { CompetitionTheme } from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingState } from "../ui";

type ShareTab = "live_email" | "whatsapp" | "static_email" | "embed";

interface DraftRow {
  match_id: number;
  scheduled_court: string;
  scheduled_start_time: string;
  schedule_slot_order: string;
  schedule_note: string;
}

function toDraftRows(matches: readonly OrganiserFinalsScheduleMatchOut[]): DraftRow[] {
  return matches.map((m) => ({
    match_id: m.match_id,
    scheduled_court: m.scheduled_court || "",
    scheduled_start_time: m.scheduled_start_time || "",
    schedule_slot_order:
      m.schedule_slot_order !== null && m.schedule_slot_order !== undefined
        ? String(m.schedule_slot_order)
        : "",
    schedule_note: m.schedule_note || "",
  }));
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below
  }
  if (typeof document !== "undefined") {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  }
  return false;
}

function downloadDataUriPng(dataUri: string, filename: string): void {
  if (typeof document === "undefined" || !dataUri) return;
  const a = document.createElement("a");
  a.href = dataUri;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

export function FinalsOrderOfPlayPanel({
  competitionSlug,
  year,
  theme,
  onOpenEditionSettings,
  onWorkspaceChanged,
}: {
  competitionSlug: string;
  year: number;
  theme: CompetitionTheme;
  onOpenEditionSettings: () => void;
  onWorkspaceChanged: () => void;
}) {
  const queryClient = useQueryClient();
  const [notesDraft, setNotesDraft] = useState("");
  const [rowsDraft, setRowsDraft] = useState<DraftRow[]>([]);
  const [dirty, setDirty] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [privacyNames, setPrivacyNames] = useState<"initial" | "first">("initial");
  const [shareTab, setShareTab] = useState<ShareTab>("live_email");
  const [showRawLiveHtml, setShowRawLiveHtml] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const scheduleQuery = useQuery({
    queryKey: ["organiser-finals", competitionSlug, year],
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/finals/",
        {
          params: { path: { competition_slug: competitionSlug, year } },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load Finals Day schedule.")
        );
      }
      return data;
    },
  });

  const exportQuery = useQuery({
    queryKey: [
      "organiser-finals-export",
      competitionSlug,
      year,
      privacyNames,
      scheduleQuery.data?.schedule_version ?? "",
    ],
    enabled: Boolean(scheduleQuery.data),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/finals/export/",
        {
          params: {
            path: { competition_slug: competitionSlug, year },
            query: { names: privacyNames },
          },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not generate share previews.")
        );
      }
      return data;
    },
  });

  const schedule = scheduleQuery.data ?? null;
  const exportData = exportQuery.data ?? null;

  useEffect(() => {
    if (schedule) {
      setNotesDraft(schedule.finals_day_notes || "");
      setRowsDraft(toDraftRows(schedule.matches ?? []));
      setDirty(false);
    }
  }, [schedule?.edition_id, schedule?.schedule_version, schedule?.finals_day_notes, schedule?.total_finals_count]);

  const matchMetaById = useMemo(() => {
    const map = new Map<number, OrganiserFinalsScheduleMatchOut>();
    for (const m of schedule?.matches ?? []) {
      map.set(m.match_id, m);
    }
    return map;
  }, [schedule?.matches]);

  const courtSuggestions = useMemo(() => {
    const set = new Set<string>(SUGGESTED_FINALS_COURTS);
    for (const c of schedule?.courts ?? []) {
      if (c.trim()) set.add(c.trim());
    }
    return Array.from(set);
  }, [schedule?.courts]);

  const updateRow = (matchId: number, patch: Partial<DraftRow>) => {
    setRowsDraft((prev) =>
      prev.map((r) => (r.match_id === matchId ? { ...r, ...patch } : r))
    );
    setDirty(true);
    setNotice(null);
  };

  const clearRow = (matchId: number) => {
    updateRow(matchId, {
      scheduled_court: "",
      scheduled_start_time: "",
      schedule_slot_order: "",
      schedule_note: "",
    });
  };

  const moveRow = (matchId: number, dir: -1 | 1) => {
    setRowsDraft((prev) => {
      const idx = prev.findIndex((r) => r.match_id === matchId);
      const targetIdx = idx + dir;
      if (idx < 0 || targetIdx < 0 || targetIdx >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(idx, 1);
      copy.splice(targetIdx, 0, item);
      // Assign sequential slot orders to all scheduled rows in their new visual order
      let nextOrder = 1;
      return copy.map((r) => {
        const isSched = Boolean(
          r.scheduled_court.trim() ||
            r.scheduled_start_time.trim() ||
            r.schedule_note.trim() ||
            r.schedule_slot_order.trim()
        );
        if (!isSched) return r;
        const assigned = String(nextOrder);
        nextOrder += 1;
        return { ...r, schedule_slot_order: assigned };
      });
    });
    setDirty(true);
    setNotice(null);
  };

  const handleAutoOrder = () => {
    setRowsDraft((prev) => autoOrderFinalsSlots(prev));
    setDirty(true);
    setNotice(null);
  };

  const saveMutation = useMutation({
    mutationFn: async () => {
      const slots = rowsDraft.map((r) => {
        const ordRaw = r.schedule_slot_order.trim();
        let ord: number | null = null;
        if (ordRaw) {
          const parsed = Number(ordRaw);
          if (!Number.isInteger(parsed) || parsed < 1 || parsed > 999) {
            throw new Error(`Order must be a whole number 1–999 (got "${ordRaw}").`);
          }
          ord = parsed;
        }
        return {
          match_id: r.match_id,
          scheduled_court: r.scheduled_court.trim(),
          scheduled_start_time: r.scheduled_start_time.trim() || null,
          schedule_slot_order: ord,
          schedule_note: r.schedule_note.trim(),
        };
      });

      const { data, error } = await apiClient.PUT(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/finals/",
        {
          params: { path: { competition_slug: competitionSlug, year } },
          body: {
            finals_day_notes: notesDraft,
            slots,
          },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not save Finals Day Order of Play.")
        );
      }
      return data;
    },
    onSuccess: (saved) => {
      setNotesDraft(saved.finals_day_notes || "");
      setRowsDraft(toDraftRows(saved.matches ?? []));
      setDirty(false);
      setNotice({
        kind: "ok",
        text: `Saved Finals Day Order of Play (${saved.scheduled_count} scheduled). Live email & WhatsApp views update automatically.`,
      });
      void queryClient.invalidateQueries({
        queryKey: ["organiser-finals", competitionSlug, year],
      });
      void queryClient.invalidateQueries({
        queryKey: ["organiser-finals-export", competitionSlug, year],
      });
      void queryClient.invalidateQueries({
        queryKey: ["competition-finals", competitionSlug, year],
      });
      void queryClient.invalidateQueries({
        queryKey: ["competition-edition", competitionSlug, year],
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ kind: "err", text: err.message });
    },
  });

  const handleCopy = async (key: string, text: string) => {
    const ok = await copyText(text);
    setCopiedKey(ok ? key : `${key}-fail`);
    setTimeout(() => setCopiedKey(null), 2400);
  };

  if (scheduleQuery.isLoading) {
    return <LoadingState label="Loading Finals Day Order of Play..." />;
  }

  if (scheduleQuery.error || !schedule) {
    return (
      <ErrorState
        message={
          (scheduleQuery.error as Error)?.message ||
          "Could not load Finals Day schedule."
        }
        onRetry={() => void scheduleQuery.refetch()}
      />
    );
  }

  const longDate = formatLongFinalsDate(schedule.finals_date);
  const pngFilename = `${competitionSlug}-${year}-finals-order-of-play.png`;
  const datalistId = `finals-courts-${competitionSlug}-${year}`;

  return (
    <View style={styles.container}>
      {/* Editor Card */}
      <Card style={[styles.sectionCard, { borderTopWidth: 3, borderTopColor: theme.primary }]}>
        <View style={styles.headerRow}>
          <View style={{ flex: 1, gap: 3 }}>
            <Text style={styles.title}>Finals Day Order of Play</Text>
            <View style={styles.subtitleRow}>
              <Text style={styles.subtitle}>
                {longDate ? `Finals Day: ${longDate}` : "No Finals Day date set yet"}
                {" · "}
                {schedule.scheduled_count} of {schedule.total_finals_count} finals scheduled
              </Text>
              {!longDate ? (
                <Pressable onPress={onOpenEditionSettings}>
                  <Text style={[styles.inlineLink, { color: theme.accent }]}>
                    Set &quot;To (Finals Day)&quot; in Edition →
                  </Text>
                </Pressable>
              ) : null}
            </View>
          </View>
          <View style={styles.headerActions}>
            <Button
              label="Auto-order by Time & Court"
              size="sm"
              variant="outline"
              onPress={handleAutoOrder}
              disabled={rowsDraft.length === 0}
            />
            <Button
              label={dirty ? "Save Order of Play *" : "Save Order of Play"}
              size="sm"
              loading={saveMutation.isPending}
              onPress={() => saveMutation.mutate()}
              style={{ backgroundColor: theme.accent, borderColor: theme.accent }}
            />
          </View>
        </View>

        {notice ? (
          <View
            style={[
              styles.noticeBox,
              notice.kind === "err" ? styles.noticeErr : styles.noticeOk,
            ]}
          >
            <Text
              style={[
                styles.noticeText,
                { color: notice.kind === "err" ? colors.danger : colors.courtGreen },
              ]}
            >
              {notice.text}
            </Text>
          </View>
        ) : null}

        {(schedule.draws_without_final?.length ?? 0) > 0 ? (
          <View style={styles.infoBox}>
            <Ionicons name="information-circle-outline" size={16} color="#1D4ED8" />
            <Text style={styles.infoText}>
              Draws without a generated bracket / Final yet:{" "}
              {(schedule.draws_without_final ?? []).join(", ")}
            </Text>
          </View>
        ) : null}

        <View style={styles.notesField}>
          <Text style={styles.fieldLabel}>Finals Day Public Banner Note (optional)</Text>
          <TextInput
            value={notesDraft}
            onChangeText={(txt) => {
              setNotesDraft(txt);
              setDirty(true);
            }}
            placeholder="e.g. Bar & BBQ from 12:30 · Trophy presentation on the terrace after the last final"
            placeholderTextColor={colors.textMuted}
            style={styles.textInput}
          />
        </View>

        {rowsDraft.length === 0 ? (
          <EmptyState
            title="No Final Matches Yet"
            message="Generate knockout brackets in the Draw tab to populate Main & Plate Final matches here."
          />
        ) : Platform.OS === "web" ? (
          <div style={tableWrapStyle}>
            <datalist id={datalistId}>
              {courtSuggestions.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>
            <table style={tableStyle}>
              <thead>
                <tr style={theadRowStyle}>
                  <th style={{ ...thStyle, width: 92 }}>Order</th>
                  <th style={{ ...thStyle, width: 200 }}>Event</th>
                  <th style={{ ...thStyle, minWidth: 230 }}>Finalists (Private preview)</th>
                  <th style={{ ...thStyle, width: 120 }}>Start Time</th>
                  <th style={{ ...thStyle, width: 150 }}>Court</th>
                  <th style={{ ...thStyle, minWidth: 180 }}>Note</th>
                  <th style={{ ...thStyle, width: 42 }} />
                </tr>
              </thead>
              <tbody>
                {rowsDraft.map((row, idx) => {
                  const meta = matchMetaById.get(row.match_id);
                  if (!meta) return null;
                  const isRowSched = Boolean(
                    row.scheduled_court.trim() ||
                      row.scheduled_start_time.trim() ||
                      row.schedule_note.trim() ||
                      row.schedule_slot_order.trim()
                  );
                  return (
                    <tr
                      key={row.match_id}
                      style={{
                        backgroundColor: idx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                        borderBottom: "1px solid #E2E8F0",
                      }}
                    >
                      <td style={tdStyle}>
                        <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                          <input
                            type="number"
                            min={1}
                            max={999}
                            value={row.schedule_slot_order}
                            placeholder="—"
                            onChange={(e) =>
                              updateRow(row.match_id, {
                                schedule_slot_order: e.target.value,
                              })
                            }
                            style={{ ...cellInputStyle, width: 46, textAlign: "center" }}
                            aria-label={`Order for ${meta.draw_name}`}
                          />
                          <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
                            <button
                              type="button"
                              onClick={() => moveRow(row.match_id, -1)}
                              disabled={idx === 0}
                              style={moveBtnStyle}
                              title="Move up"
                            >
                              ▲
                            </button>
                            <button
                              type="button"
                              onClick={() => moveRow(row.match_id, 1)}
                              disabled={idx === rowsDraft.length - 1}
                              style={moveBtnStyle}
                              title="Move down"
                            >
                              ▼
                            </button>
                          </div>
                        </div>
                      </td>
                      <td style={tdStyle}>
                        <div style={{ fontWeight: 700, color: "#0F172A", fontSize: 13 }}>
                          {meta.draw_name}
                        </div>
                        <div style={{ marginTop: 3, display: "flex", gap: 4, flexWrap: "wrap" }}>
                          <Badge
                            label={meta.is_plate ? "Plate" : "Main"}
                            variant={meta.is_plate ? "amber" : "blue"}
                          />
                          {meta.is_decided && meta.score_display ? (
                            <Badge label={meta.score_display} variant="green" />
                          ) : null}
                        </div>
                      </td>
                      <td style={tdStyle}>
                        <div style={{ fontSize: 13, fontWeight: 600, color: "#0F172A" }}>
                          {meta.entrant_a_label} <span style={{ color: "#64748B", fontWeight: 400 }}>vs</span> {meta.entrant_b_label}
                        </div>
                        <div style={{ fontSize: 11, color: "#64748B", marginTop: 2 }}>
                          Export: {meta.privacy_preview_a} vs {meta.privacy_preview_b}
                        </div>
                      </td>
                      <td style={tdStyle}>
                        <input
                          type="time"
                          value={row.scheduled_start_time}
                          onChange={(e) =>
                            updateRow(row.match_id, {
                              scheduled_start_time: e.target.value,
                            })
                          }
                          style={cellInputStyle}
                          aria-label={`Start time for ${meta.draw_name}`}
                        />
                      </td>
                      <td style={tdStyle}>
                        <input
                          type="text"
                          list={datalistId}
                          value={row.scheduled_court}
                          placeholder="e.g. Court 1"
                          onChange={(e) =>
                            updateRow(row.match_id, {
                              scheduled_court: e.target.value,
                            })
                          }
                          style={cellInputStyle}
                          aria-label={`Court for ${meta.draw_name}`}
                        />
                      </td>
                      <td style={tdStyle}>
                        <input
                          type="text"
                          value={row.schedule_note}
                          placeholder="e.g. Followed by / Umpired"
                          maxLength={200}
                          onChange={(e) =>
                            updateRow(row.match_id, {
                              schedule_note: e.target.value,
                            })
                          }
                          style={cellInputStyle}
                          aria-label={`Note for ${meta.draw_name}`}
                        />
                      </td>
                      <td style={{ ...tdStyle, textAlign: "center" }}>
                        {isRowSched ? (
                          <button
                            type="button"
                            onClick={() => clearRow(row.match_id)}
                            title="Clear schedule slot"
                            style={clearBtnStyle}
                          >
                            ×
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </Card>

      {/* Share & Embed Studio */}
      <Card style={styles.sectionCard}>
        <View style={styles.headerRow}>
          <View style={{ flex: 1, gap: 2 }}>
            <Text style={styles.title}>Share &amp; Embed Studio</Text>
            <Text style={styles.subtitle}>
              Privacy lock active — surnames are never included in emails, WhatsApp messages, embeds, or PNG cards.
            </Text>
          </View>
          <View style={styles.pillRow}>
            {(
              [
                { id: "initial", label: "First + Initial (Alice H.)" },
                { id: "first", label: "First Name Only (Alice)" },
              ] as const
            ).map((opt) => {
              const active = privacyNames === opt.id;
              return (
                <Pressable
                  key={opt.id}
                  onPress={() => setPrivacyNames(opt.id)}
                  style={[
                    styles.togglePill,
                    active && {
                      backgroundColor: theme.primary,
                      borderColor: theme.primary,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.togglePillText,
                      active && styles.togglePillTextActive,
                    ]}
                  >
                    {opt.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </View>

        {!schedule.is_public ? (
          <View style={styles.draftWarnBox}>
            <Ionicons name="warning-outline" size={18} color="#92400E" />
            <Text style={styles.draftWarnText}>
              This edition is currently a Draft. Email clients, WhatsApp, and website embeds cannot fetch the live PNG or live page until you toggle this edition to Public. The preview below shows exactly what members will see once published.
            </Text>
          </View>
        ) : null}

        {dirty ? (
          <View style={styles.infoBox}>
            <Ionicons name="information-circle-outline" size={16} color="#1D4ED8" />
            <Text style={styles.infoText}>
              You have unsaved schedule changes. Click &quot;Save Order of Play&quot; above to update the live graphic and share snippets.
            </Text>
          </View>
        ) : null}

        <View style={styles.shareTabs}>
          {(
            [
              { id: "live_email", label: "Live Email HTML (Recommended)" },
              { id: "whatsapp", label: "WhatsApp" },
              { id: "static_email", label: "Static Email HTML & Text" },
              { id: "embed", label: "Website Embed (iframe)" },
            ] as const
          ).map((t) => {
            const active = shareTab === t.id;
            return (
              <Pressable
                key={t.id}
                onPress={() => setShareTab(t.id)}
                style={[
                  styles.shareTabBtn,
                  active && {
                    backgroundColor: theme.accent,
                    borderColor: theme.accent,
                  },
                ]}
              >
                <Text
                  style={[
                    styles.shareTabText,
                    active && styles.shareTabTextActive,
                  ]}
                >
                  {t.label}
                </Text>
              </Pressable>
            );
          })}
        </View>

        {exportQuery.isLoading ? (
          <LoadingState label="Rendering live schedule graphic & snippets..." />
        ) : exportQuery.error || !exportData ? (
          <ErrorState
            message={
              (exportQuery.error as Error)?.message ||
              "Could not generate share bundle."
            }
            onRetry={() => void exportQuery.refetch()}
          />
        ) : shareTab === "live_email" ? (
          <View style={styles.tabBody}>
            <Text style={styles.helperText}>
              Paste this HTML into Gmail (via inspect/paste or Mailchimp/ClubSolutions). Email clients block scripts/iframes, so the live schedule is embedded as a dynamic PNG served with no-cache headers — whenever you update times, courts, or scores, everyone who opens or re-opens the email sees the latest schedule automatically.
            </Text>
            <View style={styles.actionRow}>
              <Button
                label={copiedKey === "live_html" ? "Copied HTML ✓" : "Copy Live Email HTML"}
                size="sm"
                onPress={() => void handleCopy("live_html", exportData.live_email_html)}
                style={{ backgroundColor: theme.accent, borderColor: theme.accent }}
              />
              <Button
                label={copiedKey === "subject" ? "Copied Subject ✓" : "Copy Subject"}
                size="sm"
                variant="outline"
                onPress={() => void handleCopy("subject", exportData.subject)}
              />
              <Button
                label={copiedKey === "img_url" ? "Copied URL ✓" : "Copy Live Image URL"}
                size="sm"
                variant="outline"
                onPress={() => void handleCopy("img_url", exportData.live_image_url)}
              />
              <Button
                label="Download PNG"
                size="sm"
                variant="outline"
                onPress={() =>
                  downloadDataUriPng(exportData.preview_image_data_uri, pngFilename)
                }
              />
            </View>
            {Platform.OS === "web" ? (
              <div style={previewFrameStyle}>
                <img
                  src={exportData.preview_image_data_uri}
                  alt={`${exportData.edition_name} Finals Day Order of Play preview`}
                  style={{ display: "block", width: "100%", maxWidth: 640, height: "auto", margin: "0 auto", borderRadius: 12 }}
                />
              </div>
            ) : null}
            <Pressable
              onPress={() => setShowRawLiveHtml((v) => !v)}
              style={styles.rawToggle}
            >
              <Text style={styles.rawToggleText}>
                {showRawLiveHtml ? "Hide raw HTML snippet ▲" : "Show raw HTML snippet ▼"}
              </Text>
            </Pressable>
            {showRawLiveHtml && Platform.OS === "web" ? (
              <pre style={codeBlockStyle}>{exportData.live_email_html}</pre>
            ) : null}
          </View>
        ) : shareTab === "whatsapp" ? (
          <View style={styles.tabBody}>
            <Text style={styles.helperText}>
              WhatsApp does not support embedded HTML, so paste the message below — the live link at the bottom automatically shows an up-to-date schedule preview card in chat, or attach the downloaded PNG directly.
            </Text>
            <View style={styles.actionRow}>
              <Button
                label={copiedKey === "wa" ? "Copied Message ✓" : "Copy WhatsApp Message"}
                size="sm"
                onPress={() => void handleCopy("wa", exportData.whatsapp_text)}
                style={{ backgroundColor: colors.courtGreen, borderColor: colors.courtGreen }}
              />
              {Platform.OS === "web" ? (
                <a
                  href={buildWhatsAppShareUrl(exportData.whatsapp_text)}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={externalBtnStyle}
                >
                  Open in WhatsApp ↗
                </a>
              ) : null}
              <Button
                label={copiedKey === "wa_link" ? "Copied Link ✓" : "Copy Live Link"}
                size="sm"
                variant="outline"
                onPress={() => void handleCopy("wa_link", exportData.live_page_url)}
              />
              <Button
                label="Download PNG Image"
                size="sm"
                variant="outline"
                onPress={() =>
                  downloadDataUriPng(exportData.preview_image_data_uri, pngFilename)
                }
              />
            </View>
            {Platform.OS === "web" ? (
              <pre style={waPreviewStyle}>{exportData.whatsapp_text}</pre>
            ) : null}
          </View>
        ) : shareTab === "static_email" ? (
          <View style={styles.tabBody}>
            <Text style={styles.helperText}>
              100% inline-styled HTML table with zero external images — great fallback if recipients have email images blocked. Does not auto-update after sending (includes a link to live updates).
            </Text>
            <View style={styles.actionRow}>
              <Button
                label={copiedKey === "static_html" ? "Copied Static HTML ✓" : "Copy Static HTML Table"}
                size="sm"
                onPress={() => void handleCopy("static_html", exportData.static_email_html)}
                style={{ backgroundColor: theme.accent, borderColor: theme.accent }}
              />
              <Button
                label={copiedKey === "plain_txt" ? "Copied Text ✓" : "Copy Plain Text"}
                size="sm"
                variant="outline"
                onPress={() => void handleCopy("plain_txt", exportData.plain_text_email)}
              />
            </View>
            {Platform.OS === "web" ? (
              <div style={staticGridStyle}>
                <div style={previewFrameStyle}>
                  <iframe
                    srcDoc={exportData.static_email_html}
                    sandbox=""
                    title="Static Email HTML Preview"
                    style={{ width: "100%", height: 440, border: 0, background: "#FFFFFF" }}
                  />
                </div>
                <pre style={waPreviewStyle}>{exportData.plain_text_email}</pre>
              </div>
            ) : null}
          </View>
        ) : (
          <View style={styles.tabBody}>
            <Text style={styles.helperText}>
              Inject this live HTML &lt;iframe&gt; snippet into club websites (e.g. WordPress, ClubSpark, newsletter microsites). It renders privacy-safe names and updates automatically with zero JavaScript.
            </Text>
            <View style={styles.actionRow}>
              <Button
                label={copiedKey === "iframe" ? "Copied iFrame HTML ✓" : "Copy Live iFrame HTML"}
                size="sm"
                onPress={() => void handleCopy("iframe", exportData.iframe_embed_html)}
                style={{ backgroundColor: theme.accent, borderColor: theme.accent }}
              />
              {Platform.OS === "web" ? (
                <a
                  href={exportData.live_page_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={externalBtnStyle}
                >
                  Open Live Page ↗
                </a>
              ) : null}
            </View>
            {Platform.OS === "web" ? (
              <pre style={codeBlockStyle}>{exportData.iframe_embed_html}</pre>
            ) : null}
          </View>
        )}
      </Card>
    </View>
  );
}

const tableWrapStyle: React.CSSProperties = {
  overflowX: "auto",
  border: "1px solid #E2E8F0",
  borderRadius: 10,
};

const tableStyle: React.CSSProperties = {
  width: "100%",
  borderCollapse: "collapse",
  fontSize: 13,
};

const theadRowStyle: React.CSSProperties = {
  backgroundColor: "#F1F5F9",
  borderBottom: "1px solid #CBD5E1",
};

const thStyle: React.CSSProperties = {
  textAlign: "left",
  padding: "9px 10px",
  fontSize: 11,
  fontWeight: 800,
  color: "#475569",
  textTransform: "uppercase",
  letterSpacing: "0.04em",
};

const tdStyle: React.CSSProperties = {
  padding: "8px 10px",
  verticalAlign: "middle",
};

const cellInputStyle: React.CSSProperties = {
  width: "100%",
  padding: "6px 8px",
  border: "1px solid #CBD5E1",
  borderRadius: 6,
  fontSize: 13,
  color: "#0F172A",
  backgroundColor: "#FFFFFF",
  boxSizing: "border-box",
};

const moveBtnStyle: React.CSSProperties = {
  border: "1px solid #CBD5E1",
  backgroundColor: "#F8FAFC",
  color: "#334155",
  borderRadius: 4,
  fontSize: 9,
  lineHeight: "11px",
  padding: "1px 4px",
  cursor: "pointer",
};

const clearBtnStyle: React.CSSProperties = {
  border: "1px solid #FECACA",
  backgroundColor: "#FEF2F2",
  color: "#B91C1C",
  borderRadius: 6,
  width: 26,
  height: 26,
  fontSize: 16,
  lineHeight: "18px",
  cursor: "pointer",
};

const previewFrameStyle: React.CSSProperties = {
  backgroundColor: "#F1F5F9",
  border: "1px solid #E2E8F0",
  borderRadius: 12,
  padding: 14,
  overflow: "hidden",
};

const codeBlockStyle: React.CSSProperties = {
  backgroundColor: "#0F172A",
  color: "#E2E8F0",
  borderRadius: 10,
  padding: 14,
  fontSize: 12,
  lineHeight: 1.5,
  overflowX: "auto",
  whiteSpace: "pre-wrap",
  wordBreak: "break-word",
  margin: 0,
};

const waPreviewStyle: React.CSSProperties = {
  backgroundColor: "#F0FDF4",
  border: "1px solid #BBF7D0",
  color: "#14532D",
  borderRadius: 10,
  padding: 14,
  fontSize: 13,
  lineHeight: 1.5,
  whiteSpace: "pre-wrap",
  wordBreak: "break-word",
  margin: 0,
  fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif",
};

const staticGridStyle: React.CSSProperties = {
  display: "grid",
  gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
  gap: 12,
  alignItems: "start",
};

const externalBtnStyle: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  padding: "7px 12px",
  borderRadius: 8,
  border: "1px solid #CBD5E1",
  backgroundColor: "#FFFFFF",
  color: "#0F172A",
  fontSize: 13,
  fontWeight: 700,
  textDecoration: "none",
};

const styles = StyleSheet.create({
  container: {
    gap: spacing.lg,
  },
  sectionCard: {
    gap: spacing.md,
  },
  headerRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  title: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  subtitleRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  subtitle: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
  },
  inlineLink: {
    fontSize: 13,
    fontWeight: "700",
  },
  headerActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.xs,
  },
  noticeBox: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.md,
    borderWidth: 1,
  },
  noticeOk: {
    backgroundColor: "#F0FDF4",
    borderColor: "#BBF7D0",
  },
  noticeErr: {
    backgroundColor: "#FEF2F2",
    borderColor: "#FECACA",
  },
  noticeText: {
    fontSize: 13,
    fontWeight: "700",
  },
  infoBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.md,
    backgroundColor: "#EFF6FF",
    borderWidth: 1,
    borderColor: "#BFDBFE",
  },
  infoText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "600",
    color: "#1E40AF",
  },
  draftWarnBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.md,
    backgroundColor: "#FFFBEB",
    borderWidth: 1,
    borderColor: "#FDE68A",
  },
  draftWarnText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "700",
    color: "#92400E",
  },
  notesField: {
    gap: 6,
  },
  fieldLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
    textTransform: "uppercase",
  },
  textInput: {
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 9,
    fontSize: 13,
    color: colors.text,
    backgroundColor: colors.surface,
  },
  pillRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  togglePill: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  togglePillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  togglePillTextActive: {
    color: colors.white,
  },
  shareTabs: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingBottom: spacing.sm,
  },
  shareTabBtn: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  shareTabText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  shareTabTextActive: {
    color: colors.white,
    fontWeight: "800",
  },
  tabBody: {
    gap: spacing.md,
  },
  helperText: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textSecondary,
    lineHeight: 19,
  },
  actionRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.xs,
  },
  rawToggle: {
    alignSelf: "flex-start",
    paddingVertical: 4,
  },
  rawToggleText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.linkBlue,
  },
});
