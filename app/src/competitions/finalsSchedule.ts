import type { FinalsScheduleMatchOut } from "../api/types";

export const SUGGESTED_FINALS_COURTS = [
  "Brookside 1",
  "Brookside 2",
  "Brookside 3",
  "Brookside 4",
  "Main 1",
  "Main 2",
  "Main 3",
  "Main 4",
  "School 1",
  "School 2",
  "School 3",
  "School 4",
] as const;

const DAYS = [
  "Sunday",
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
] as const;

const MONTHS_LONG = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;

export function formatLongFinalsDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso.trim());
  if (!m) return iso;
  const year = Number(m[1]);
  const monthIdx = Number(m[2]) - 1;
  const day = Number(m[3]);
  const monthName = MONTHS_LONG[monthIdx];
  if (!monthName || day < 1 || day > 31) return iso;
  const dt = new Date(Date.UTC(year, monthIdx, day));
  const dayName = DAYS[dt.getUTCDay()];
  return `${dayName} ${day} ${monthName} ${year}`;
}

export function buildWhatsAppShareUrl(text: string): string {
  return `https://wa.me/?text=${encodeURIComponent(text)}`;
}

export function buildLiveFinalsUrl(
  apiBaseUrl: string,
  competitionSlug: string,
  year: number,
  names: "initial" | "first" = "initial"
): string {
  const base = apiBaseUrl.trim().replace(/\/+$/, "");
  return `${base}/v1/competitions/${encodeURIComponent(competitionSlug)}/${year}/finals/live/?names=${names}`;
}

export function formatCompactMatchSchedule(match: {
  scheduled_court?: string | null;
  scheduled_start_time?: string | null;
  schedule_note?: string | null;
}): string | null {
  const parts: string[] = [];
  const court = (match.scheduled_court ?? "").trim();
  const time = (match.scheduled_start_time ?? "").trim();
  const note = (match.schedule_note ?? "").trim();
  if (court) parts.push(court);
  if (time) parts.push(time);
  if (note) parts.push(note);
  return parts.length > 0 ? parts.join(" · ") : null;
}

export function filterFinalsMatches(
  matches: readonly FinalsScheduleMatchOut[],
  opts: { scope: "all" | "main" | "plate"; court: string | null }
): FinalsScheduleMatchOut[] {
  return matches.filter((m) => {
    if (opts.scope === "main" && m.is_plate) return false;
    if (opts.scope === "plate" && !m.is_plate) return false;
    if (opts.court && (m.scheduled_court ?? "").trim() !== opts.court) {
      return false;
    }
    return true;
  });
}

function naturalCourtCompare(a: string, b: string): number {
  const ax = a.toLowerCase().split(/(\d+)/).filter(Boolean);
  const bx = b.toLowerCase().split(/(\d+)/).filter(Boolean);
  const len = Math.max(ax.length, bx.length);
  for (let i = 0; i < len; i += 1) {
    if (i >= ax.length) return -1;
    if (i >= bx.length) return 1;
    const at = ax[i];
    const bt = bx[i];
    const an = /^\d+$/.test(at);
    const bn = /^\d+$/.test(bt);
    if (an && bn) {
      const diff = Number(at) - Number(bt);
      if (diff !== 0) return diff;
    } else if (at < bt) {
      return -1;
    } else if (at > bt) {
      return 1;
    }
  }
  return 0;
}

export function groupFinalsMatches(
  matches: readonly FinalsScheduleMatchOut[],
  groupBy: "time" | "court"
): Array<{ key: string; label: string; matches: FinalsScheduleMatchOut[] }> {
  const map = new Map<string, FinalsScheduleMatchOut[]>();
  const order: string[] = [];

  for (const m of matches) {
    const label =
      groupBy === "court"
        ? (m.scheduled_court ?? "").trim() || "Court TBC"
        : (m.scheduled_start_time ?? "").trim() ||
          (m.schedule_slot_order ? `Slot #${m.schedule_slot_order}` : "Order TBC");
    const existing = map.get(label);
    if (existing) {
      existing.push(m);
    } else {
      map.set(label, [m]);
      order.push(label);
    }
  }

  if (groupBy === "court") {
    order.sort((a, b) => {
      if (a === "Court TBC") return 1;
      if (b === "Court TBC") return -1;
      return naturalCourtCompare(a, b);
    });
  }

  return order.map((label) => ({
    key: `${groupBy}:${label}`,
    label,
    matches: map.get(label) ?? [],
  }));
}

export function autoOrderFinalsSlots<
  T extends {
    match_id: number;
    scheduled_court: string;
    scheduled_start_time: string;
    schedule_note: string;
    schedule_slot_order: string;
  },
>(rows: readonly T[]): T[] {
  const isScheduled = (r: T) =>
    Boolean(
      r.scheduled_court.trim() ||
        r.scheduled_start_time.trim() ||
        r.schedule_note.trim() ||
        r.schedule_slot_order.trim()
    );

  const scheduled = rows
    .filter(isScheduled)
    .map((r, originalIdx) => ({ r, originalIdx }));

  scheduled.sort((a, b) => {
    const ta = a.r.scheduled_start_time.trim();
    const tb = b.r.scheduled_start_time.trim();
    if (ta && tb && ta !== tb) return ta < tb ? -1 : 1;
    if (ta && !tb) return -1;
    if (!ta && tb) return 1;
    const ca = a.r.scheduled_court.trim();
    const cb = b.r.scheduled_court.trim();
    if (ca && cb) {
      const cDiff = naturalCourtCompare(ca, cb);
      if (cDiff !== 0) return cDiff;
    } else if (ca && !cb) {
      return -1;
    } else if (!ca && cb) {
      return 1;
    }
    return a.originalIdx - b.originalIdx;
  });

  const orderById = new Map<number, string>();
  scheduled.forEach((entry, idx) => {
    orderById.set(entry.r.match_id, String(idx + 1));
  });

  return rows.map((r) => ({
    ...r,
    schedule_slot_order: orderById.get(r.match_id) ?? "",
  }));
}
